"""
Clinical Decision Support System (CDSS) — Prescription Safety Engine.
Enforces NABH COP.1h, COP.1k, COP.12a, and MOM.2g clinical safety checks:
1. Empty prescription rejection
2. Duplicate medication detection (within same prescription)
3. Drug allergy & pharmacological class cross-reactivity checking
4. Drug-drug interaction (DDI) checking across current & active recent prescriptions
"""
from datetime import timedelta
from django.utils import timezone


# Pharmacological drug-class cross-reactivity map (all lowercase)
ALLERGY_CLASS_SYNONYMS = {
    'penicillin': [
        'penicillin', 'amoxicillin', 'amoxycillin', 'augmentin', 'amoxyclav',
        'ampicillin', 'piperacillin', 'tazobactam', 'cloxacillin', 'dicloxacillin',
        'flucloxacillin', 'oxacillin', 'benzathine', 'clavulanate', 'clavulanic',
    ],
    'sulfa': [
        'sulfa', 'sulfonamide', 'sulfamethoxazole', 'bactrim', 'septran',
        'cotrimoxazole', 'co-trimoxazole', 'sulfasalazine', 'sulfadiazine', 'celecoxib',
    ],
    'nsaid': [
        'nsaid', 'aspirin', 'ibuprofen', 'diclofenac', 'naproxen', 'ketorolac',
        'aceclofenac', 'piroxicam', 'meloxicam', 'indomethacin', 'mefenamic', 'etoricoxib',
    ],
    'aspirin': ['aspirin', 'ecosprin', 'salicylate', 'acetylsalicylic', 'nsaid'],
    'cephalosporin': [
        'cephalosporin', 'ceftriaxone', 'monocef', 'cefixime', 'cefuroxime',
        'cephalexin', 'cefpodoxime', 'cefoperazone', 'cefepime', 'cefazolin',
    ],
    'macrolide': ['macrolide', 'azithromycin', 'erythromycin', 'clarithromycin', 'roxithromycin'],
    'fluoroquinolone': ['fluoroquinolone', 'ciprofloxacin', 'levofloxacin', 'ofloxacin', 'moxifloxacin', 'norfloxacin'],
    'statin': ['statin', 'atorvastatin', 'rosuvastatin', 'simvastatin', 'pravastatin'],
    'opioid': ['opioid', 'morphine', 'tramadol', 'codeine', 'fentanyl', 'oxycodone', 'pethidine'],
}

# Curated clinically significant drug-drug interaction pairs
DRUG_INTERACTIONS = [
    (
        {'warfarin', 'acenocoumarol'},
        {'aspirin', 'ecosprin', 'ibuprofen', 'diclofenac', 'naproxen', 'ketorolac', 'clopidogrel'},
        'HIGH',
        'Major bleeding risk: Anticoagulant combined with antiplatelet/NSAID significantly increases GI and systemic hemorrhage risk.',
        'Avoid concurrent NSAIDs; monitor INR closely or use gastroprotection if dual therapy is clinically mandatory.',
    ),
    (
        {'metformin'},
        {'simvastatin', 'atorvastatin', 'rosuvastatin'},
        'MODERATE',
        'Metabolic / myopathy interaction: Concurrent Metformin and Statin requires monitoring for lactic acidosis and myopathy.',
        'Monitor renal function (eGFR) and muscle symptoms (CK if symptomatic); adjust statin dose if needed.',
    ),
    (
        {'clopidogrel'},
        {'omeprazole', 'esomeprazole'},
        'HIGH',
        'Reduced antiplatelet efficacy: Omeprazole/Esomeprazole inhibits CYP2C19 activation of Clopidogrel.',
        'Substitute with Pantoprazole or Rabeprazole for acid suppression.',
    ),
    (
        {'enalapril', 'ramipril', 'lisinopril', 'telmisartan', 'losartan'},
        {'spironolactone', 'potassium'},
        'HIGH',
        'Hyperkalemia risk: ACEi/ARB combined with potassium-sparing diuretic or potassium supplements can cause life-threatening hyperkalemia.',
        'Monitor serum potassium and renal function closely; avoid routine potassium supplementation.',
    ),
    (
        {'ciprofloxacin', 'levofloxacin', 'ofloxacin'},
        {'theophylline', 'tizanidine', 'warfarin'},
        'HIGH',
        'CYP1A2 inhibition / toxicity risk: Fluoroquinolones markedly elevate plasma levels of Theophylline, Tizanidine, or Warfarin.',
        'Choose an alternative antibiotic class or monitor serum drug levels / INR.',
    ),
    (
        {'azithromycin', 'clarithromycin', 'erythromycin'},
        {'simvastatin', 'atorvastatin', 'amiodarone', 'ondansetron'},
        'HIGH',
        'QT prolongation / rhabdomyolysis risk with macrolide co-administration.',
        'Temporarily hold statin or select non-interacting antibiotic; monitor ECG/QTc if unavoidable.',
    ),
    (
        {'tramadol', 'linezolid'},
        {'fluoxetine', 'sertraline', 'escitalopram', 'paroxetine', 'amitriptyline'},
        'HIGH',
        'Serotonin syndrome & seizure risk when combining serotonergic agents.',
        'Avoid combination; use non-serotonergic analgesic alternative.',
    ),
    (
        {'sildenafil', 'tadalafil'},
        {'nitroglycerin', 'isosorbide', 'sorbitrate'},
        'CRITICAL',
        'Contraindicated: Severe, potentially fatal hypotension when PDE5 inhibitors are combined with nitrates.',
        'Do NOT co-prescribe. Strictly contraindicated.',
    ),
    (
        {'methotrexate'},
        {'ibuprofen', 'diclofenac', 'naproxen', 'aspirin', 'ketorolac', 'cotrimoxazole', 'bactrim'},
        'CRITICAL',
        'Severe methotrexate toxicity (pancytopenia, hepatotoxicity, nephrotoxicity).',
        'Avoid NSAIDs and trimethoprim-sulfamethoxazole with Methotrexate.',
    ),
]


def _extract_patient_allergies(patient) -> list[str]:
    terms = []
    for a in (getattr(patient, 'allergies', None) or []):
        if isinstance(a, dict):
            val = a.get('allergen') or a.get('name') or a.get('substance') or ''
            if val:
                terms.append(str(val).strip().lower())
        elif isinstance(a, str) and a.strip():
            terms.append(a.strip().lower())
    return terms


def _expanded_allergy_tokens(allergy_term: str) -> set[str]:
    tokens = {allergy_term}
    for cls_key, members in ALLERGY_CLASS_SYNONYMS.items():
        if allergy_term == cls_key or allergy_term in members or any(m in allergy_term for m in members):
            tokens.update(members)
            tokens.add(cls_key)
    return tokens


def evaluate_prescription_safety(patient, medicines: list) -> dict:
    """
    Evaluates a list of Medicine model instances for:
      - empty_prescription
      - duplicate_drugs
      - allergy_alerts (exact + pharmacological class cross-reactivity)
      - interaction_alerts (within current Rx + active Rx from last 14 days)
    Returns {'ok': bool, 'blocking': bool, 'alerts': list[dict], 'warnings': list[str]}.
    """
    alerts = []
    warnings = []

    if not medicines:
        return {
            'ok': False,
            'blocking': True,
            'alerts': [{
                'type': 'EMPTY_PRESCRIPTION',
                'severity': 'CRITICAL',
                'message': 'A prescription must contain at least one valid medication before it can be signed or issued.',
            }],
            'warnings': ['Prescription cannot be empty.'],
        }

    # 1. Duplicate medication detection (same ID or same generic name in one Rx)
    seen_ids = set()
    seen_generics = {}
    for med in medicines:
        g_key = (med.generic_name or med.brand_name or '').strip().lower()
        if med.id in seen_ids or (g_key and g_key in seen_generics):
            msg = f"DUPLICATE MEDICATION: {med.brand_name} ({med.generic_name}) is listed more than once on this prescription."
            alerts.append({
                'type': 'DUPLICATE_MEDICATION',
                'severity': 'HIGH',
                'medicine': f"{med.brand_name} ({med.generic_name})",
                'message': msg,
            })
            warnings.append(msg)
        seen_ids.add(med.id)
        if g_key:
            seen_generics[g_key] = med.brand_name

    # 1b. NABH MOM.1a / MOM.2c High-Alert & LASA Medication Alerts
    for med in medicines:
        if getattr(med, 'is_high_alert', False):
            cat = getattr(med, 'high_risk_category', '') or 'HIGH-ALERT'
            msg = (
                f"HIGH-ALERT MEDICATION ({cat}): {med.brand_name} {getattr(med, 'strength', '')} "
                f"({med.generic_name}) requires heightened verification, dose double-check, and dual-pharmacist verification at dispensing."
            )
            alerts.append({
                'type': 'HIGH_ALERT_MEDICATION',
                'severity': 'HIGH',
                'category': cat,
                'medicine': f"{med.brand_name} {getattr(med, 'strength', '')}".strip(),
                'message': msg,
            })
            warnings.append(msg)
        if getattr(med, 'is_lasa', False):
            note = getattr(med, 'lasa_lookalike_note', '') or 'Verify exact drug name, formulation, and strength to prevent LASA confusion.'
            msg = f"LASA ALERT: {med.brand_name} {getattr(med, 'strength', '')} ({med.generic_name}) — {note}"
            alerts.append({
                'type': 'LASA_MEDICATION',
                'severity': 'MODERATE',
                'medicine': f"{med.brand_name} {getattr(med, 'strength', '')}".strip(),
                'message': msg,
            })
            warnings.append(msg)

    # 2. Allergy & cross-reactivity check
    allergy_terms = _extract_patient_allergies(patient)
    for med in medicines:
        med_text = f"{med.brand_name or ''} {med.generic_name or ''}".lower()
        for alg in allergy_terms:
            expanded = _expanded_allergy_tokens(alg)
            matched_token = next((tok for tok in expanded if tok and tok in med_text), None)
            if matched_token:
                msg = (
                    f"ALLERGY ALERT: Patient has documented '{alg}' allergy; "
                    f"{med.brand_name} ({med.generic_name}) carries cross-reactivity risk (matched '{matched_token}')."
                )
                alerts.append({
                    'type': 'DRUG_ALLERGY',
                    'severity': 'CRITICAL',
                    'allergen': alg,
                    'medicine': f"{med.brand_name} ({med.generic_name})",
                    'message': msg,
                })
                warnings.append(msg)
                break

    # 3. Drug-Drug Interaction check (current Rx + recent 14-day active prescriptions)
    active_med_texts = [(med, f"{med.brand_name or ''} {med.generic_name or ''}".lower()) for med in medicines]
    try:
        from apps.pharmacy_inventory.models import PrescriptionItem
        cutoff = timezone.now() - timedelta(days=14)
        recent_items = PrescriptionItem.objects.select_related('medicine').filter(
            prescription__patient=patient,
            prescription__created_at__gte=cutoff,
        ).exclude(prescription__status='CANCELLED')[:30]
        for ri in recent_items:
            if ri.medicine and ri.medicine.id not in seen_ids:
                active_med_texts.append((ri.medicine, f"{ri.medicine.brand_name or ''} {ri.medicine.generic_name or ''}".lower()))
    except Exception:
        pass

    reported_pairs = set()
    for i in range(len(medicines)):
        med_a = medicines[i]
        text_a = f"{med_a.brand_name or ''} {med_a.generic_name or ''}".lower()
        for med_b, text_b in active_med_texts:
            if med_a.id == med_b.id:
                continue
            pair_key = tuple(sorted([str(med_a.id), str(med_b.id)]))
            if pair_key in reported_pairs:
                continue
            for group_1, group_2, severity, mechanism, recommendation in DRUG_INTERACTIONS:
                hit_12 = any(k in text_a for k in group_1) and any(k in text_b for k in group_2)
                hit_21 = any(k in text_a for k in group_2) and any(k in text_b for k in group_1)
                if hit_12 or hit_21:
                    reported_pairs.add(pair_key)
                    msg = f"DRUG INTERACTION ({severity}): {med_a.brand_name} + {med_b.brand_name} — {mechanism} Recommendation: {recommendation}"
                    alerts.append({
                        'type': 'DRUG_INTERACTION',
                        'severity': severity,
                        'drugs': [med_a.brand_name, med_b.brand_name],
                        'message': msg,
                        'recommendation': recommendation,
                    })
                    warnings.append(msg)

    has_blocking = any(a['severity'] in ('CRITICAL', 'HIGH') for a in alerts)
    return {
        'ok': len(alerts) == 0,
        'blocking': has_blocking,
        'alerts': alerts,
        'warnings': warnings,
    }
