import uuid
from datetime import datetime, timezone
from apps.abdm.models import PatientABHAMapping

NRCES_BASE = "https://nrces.in/ndhm/fhir/r4/StructureDefinition"

PROFILE_URLS = {
    'DocumentBundle': f"{NRCES_BASE}/DocumentBundle",
    'OPConsultRecord': f"{NRCES_BASE}/OPConsultRecord",
    'PrescriptionRecord': f"{NRCES_BASE}/PrescriptionRecord",
    'DiagnosticReportRecord': f"{NRCES_BASE}/DiagnosticReportRecord",
    'DischargeSummaryRecord': f"{NRCES_BASE}/DischargeSummaryRecord",
    'Patient': f"{NRCES_BASE}/Patient",
    'Practitioner': f"{NRCES_BASE}/Practitioner",
    'Organization': f"{NRCES_BASE}/Organization",
    'Encounter': f"{NRCES_BASE}/Encounter",
    'Condition': f"{NRCES_BASE}/Condition",
    'Observation': f"{NRCES_BASE}/Observation",
    'DiagnosticReport': f"{NRCES_BASE}/DiagnosticReport",
    'Medication': f"{NRCES_BASE}/Medication",
    'MedicationRequest': f"{NRCES_BASE}/MedicationRequest",
    'AllergyIntolerance': f"{NRCES_BASE}/AllergyIntolerance",
    'Procedure': f"{NRCES_BASE}/Procedure",
}

COMPOSITION_SNOMED_CODES = {
    'OPConsultRecord': {'code': '371530004', 'display': 'Clinical consultation report'},
    'PrescriptionRecord': {'code': '440545006', 'display': 'Prescription record'},
    'DiagnosticReportRecord': {'code': '721981007', 'display': 'Diagnostic studies report'},
    'DischargeSummaryRecord': {'code': '373942005', 'display': 'Discharge summary'},
}


def _iso_now():
    return datetime.now(timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')


def _build_organization(hospital):
    org_id = str(hospital.id)
    return {
        'resourceType': 'Organization',
        'id': org_id,
        'meta': {'profile': [PROFILE_URLS['Organization']]},
        'identifier': [{'system': 'https://facility.abdm.gov.in', 'value': hospital.code}],
        'name': hospital.name,
        'telecom': ([{'system': 'phone', 'value': hospital.contact_phone}] if hospital.contact_phone else []),
    }


def _build_patient(patient_profile, hospital):
    pat_id = str(patient_profile.id)
    user = patient_profile.user_profile
    identifiers = [
        {
            'type': {'coding': [{'system': 'http://terminology.hl7.org/CodeSystem/v2-0203', 'code': 'MR', 'display': 'Medical record number'}]},
            'system': f'https://hms.aurahospital.org/{hospital.code}/mrn',
            'value': patient_profile.medical_record_number,
        }
    ]
    abha_mapping = PatientABHAMapping.objects.filter(hospital=hospital, patient=patient_profile).first()
    if abha_mapping and abha_mapping.abha_number_masked:
        identifiers.append({
            'system': 'https://healthid.abdm.gov.in',
            'value': abha_mapping.abha_number_masked,
        })
    if abha_mapping and abha_mapping.abha_address:
        identifiers.append({
            'system': 'https://phr.abdm.gov.in',
            'value': abha_mapping.abha_address,
        })

    gender_map = {'MALE': 'male', 'FEMALE': 'female', 'OTHER': 'other'}
    res = {
        'resourceType': 'Patient',
        'id': pat_id,
        'meta': {'profile': [PROFILE_URLS['Patient']]},
        'identifier': identifiers,
        'name': [{'text': user.full_name, 'family': user.last_name, 'given': [user.first_name]}],
        'gender': gender_map.get(patient_profile.gender, 'unknown'),
    }
    if patient_profile.date_of_birth:
        res['birthDate'] = patient_profile.date_of_birth.isoformat()
    if user.phone_number:
        res['telecom'] = [{'system': 'phone', 'value': user.phone_number}]
    return res


def _build_practitioner(staff_profile):
    prac_id = str(staff_profile.id)
    user = staff_profile.user_profile
    identifiers = []
    if staff_profile.medical_license_number:
        identifiers.append({'system': 'https://hpr.abdm.gov.in', 'value': staff_profile.medical_license_number})
    else:
        identifiers.append({'system': 'https://hms.aurahospital.org/employee', 'value': staff_profile.employee_id})
    return {
        'resourceType': 'Practitioner',
        'id': prac_id,
        'meta': {'profile': [PROFILE_URLS['Practitioner']]},
        'identifier': identifiers,
        'name': [{'text': f"Dr. {user.full_name}" if not user.full_name.startswith('Dr.') else user.full_name}],
    }


def _build_allergies(patient_profile):
    resources = []
    for idx, allergy in enumerate(patient_profile.allergies or []):
        text = allergy.get('allergen') if isinstance(allergy, dict) else str(allergy)
        if not text:
            continue
        resources.append({
            'resourceType': 'AllergyIntolerance',
            'id': f"allergy-{patient_profile.id}-{idx}",
            'meta': {'profile': [PROFILE_URLS['AllergyIntolerance']]},
            'clinicalStatus': {'coding': [{'system': 'http://terminology.hl7.org/CodeSystem/allergyintolerance-clinical', 'code': 'active'}]},
            'code': {'text': text},
            'patient': {'reference': f"Patient/{patient_profile.id}"},
        })
    return resources


def build_fhir_document_bundle(record_type: str, patient_profile, hospital, source_record=None) -> dict:
    """
    Maps real persisted HMS clinical records into an official NRCeS NDHM FHIR R4 DocumentBundle.
    Never fabricates clinical values; only emits resources backed by actual HMS records.
    """
    if record_type not in COMPOSITION_SNOMED_CODES:
        raise ValueError(f"Unsupported ABDM FHIR record_type: {record_type}")

    bundle_id = str(uuid.uuid4())
    comp_id = str(uuid.uuid4())
    timestamp = _iso_now()

    org_res = _build_organization(hospital)
    pat_res = _build_patient(patient_profile, hospital)
    entries = [org_res, pat_res]
    sections = []
    author_ref = {'reference': f"Organization/{org_res['id']}", 'display': hospital.name}
    encounter_ref = None

    # Allergies (from real PatientProfile.allergies)
    allergy_resources = _build_allergies(patient_profile)
    if allergy_resources:
        entries.extend(allergy_resources)
        sections.append({
            'title': 'Allergies',
            'code': {'coding': [{'system': 'http://snomed.info/sct', 'code': '722446000', 'display': 'Allergy record'}]},
            'entry': [{'reference': f"AllergyIntolerance/{a['id']}"} for a in allergy_resources],
        })

    if record_type == 'OPConsultRecord' and source_record is not None:
        # source_record is clinical.Appointment
        if getattr(source_record, 'doctor', None):
            prac = _build_practitioner(source_record.doctor)
            entries.append(prac)
            author_ref = {'reference': f"Practitioner/{prac['id']}"}

        enc_id = str(source_record.id)
        encounter_res = {
            'resourceType': 'Encounter',
            'id': enc_id,
            'meta': {'profile': [PROFILE_URLS['Encounter']]},
            'status': 'finished' if source_record.status == 'COMPLETED' else 'in-progress',
            'class': {'system': 'http://terminology.hl7.org/CodeSystem/v3-ActCode', 'code': 'AMB', 'display': 'ambulatory'},
            'subject': {'reference': f"Patient/{pat_res['id']}"},
            'period': {'start': source_record.appointment_date.isoformat()},
        }
        entries.append(encounter_res)
        encounter_ref = {'reference': f"Encounter/{enc_id}"}

        if source_record.chief_complaint or source_record.diagnosis:
            cond_id = f"cond-{source_record.id}"
            cond_res = {
                'resourceType': 'Condition',
                'id': cond_id,
                'meta': {'profile': [PROFILE_URLS['Condition']]},
                'clinicalStatus': {'coding': [{'system': 'http://terminology.hl7.org/CodeSystem/condition-clinical', 'code': 'active'}]},
                'code': {'text': source_record.diagnosis or source_record.chief_complaint},
                'subject': {'reference': f"Patient/{pat_res['id']}"},
                'encounter': encounter_ref,
            }
            entries.append(cond_res)
            sections.append({
                'title': 'Chief Complaints & Diagnosis',
                'code': {'coding': [{'system': 'http://snomed.info/sct', 'code': '422843007', 'display': 'Chief complaint section'}]},
                'entry': [{'reference': f"Condition/{cond_id}"}],
            })

        vitals = source_record.vitals or {}
        vital_entries = []
        for k, v in vitals.items():
            if v in (None, ''):
                continue
            obs_id = f"obs-{source_record.id}-{k}"
            obs_res = {
                'resourceType': 'Observation',
                'id': obs_id,
                'meta': {'profile': [PROFILE_URLS['Observation']]},
                'status': 'final',
                'code': {'text': str(k)},
                'subject': {'reference': f"Patient/{pat_res['id']}"},
                'valueString': str(v),
            }
            entries.append(obs_res)
            vital_entries.append({'reference': f"Observation/{obs_id}"})
        if vital_entries:
            sections.append({
                'title': 'Vital Signs & Physical Examination',
                'code': {'coding': [{'system': 'http://snomed.info/sct', 'code': '425044008', 'display': 'Physical exam section'}]},
                'entry': vital_entries,
            })

    elif record_type == 'PrescriptionRecord' and source_record is not None:
        # source_record is pharmacy_inventory.Prescription
        prescriber = getattr(source_record, 'prescribed_by', None) or getattr(source_record, 'doctor', None)
        if prescriber:
            prac = _build_practitioner(prescriber)
            entries.append(prac)
            author_ref = {'reference': f"Practitioner/{prac['id']}"}

        med_refs = []
        for item in source_record.items.select_related('medicine').all():
            med_id = f"med-{item.medicine_id or item.id}"
            med_req_id = f"medreq-{item.id}"
            med_name = item.medicine.name if getattr(item, 'medicine', None) else (getattr(item, 'medicine_name', None) or 'Prescribed Medicine')
            entries.append({
                'resourceType': 'Medication',
                'id': med_id,
                'meta': {'profile': [PROFILE_URLS['Medication']]},
                'code': {'text': med_name},
            })
            entries.append({
                'resourceType': 'MedicationRequest',
                'id': med_req_id,
                'meta': {'profile': [PROFILE_URLS['MedicationRequest']]},
                'status': 'active',
                'intent': 'order',
                'medicationReference': {'reference': f"Medication/{med_id}"},
                'subject': {'reference': f"Patient/{pat_res['id']}"},
                'authoredOn': source_record.created_at.isoformat(),
                'dosageInstruction': [{'text': f"{getattr(item, 'dosage', '')} | {getattr(item, 'frequency', '')} | {getattr(item, 'duration', '')}"}],
            })
            med_refs.append({'reference': f"MedicationRequest/{med_req_id}"})
        if med_refs:
            sections.append({
                'title': 'Medications',
                'code': {'coding': [{'system': 'http://snomed.info/sct', 'code': '440545006', 'display': 'Prescription record'}]},
                'entry': med_refs,
            })

    elif record_type == 'DiagnosticReportRecord' and source_record is not None:
        # source_record is clinical.DiagnosticReport
        rep_id = str(source_record.id)
        issued_dt = getattr(source_record, 'released_at', None) or getattr(source_record, 'updated_at', None) or source_record.created_at
        diag_res = {
            'resourceType': 'DiagnosticReport',
            'id': rep_id,
            'meta': {'profile': [PROFILE_URLS['DiagnosticReport']]},
            'status': 'final' if getattr(source_record, 'status', '') in ('APPROVED', 'RELEASED', 'VERIFIED', 'FINAL') else 'preliminary',
            'code': {'text': getattr(source_record, 'report_title', '') or getattr(source_record, 'report_number', '') or 'Diagnostic Report'},
            'subject': {'reference': f"Patient/{pat_res['id']}"},
            'issued': issued_dt.isoformat() if issued_dt else timestamp,
            'conclusion': getattr(source_record, 'impression', '') or getattr(source_record, 'findings', '') or getattr(source_record, 'clinical_notes', '') or '',
        }
        entries.append(diag_res)
        sections.append({
            'title': 'Diagnostic Report',
            'code': {'coding': [{'system': 'http://snomed.info/sct', 'code': '721981007', 'display': 'Diagnostic studies report'}]},
            'entry': [{'reference': f"DiagnosticReport/{rep_id}"}],
        })

    elif record_type == 'DischargeSummaryRecord' and source_record is not None:
        # source_record is clinical.InpatientAdmission
        doc = getattr(source_record, 'admitting_doctor', None) or getattr(source_record, 'attending_doctor', None)
        if doc:
            prac = _build_practitioner(doc)
            entries.append(prac)
            author_ref = {'reference': f"Practitioner/{prac['id']}"}

        enc_id = str(source_record.id)
        enc_res = {
            'resourceType': 'Encounter',
            'id': enc_id,
            'meta': {'profile': [PROFILE_URLS['Encounter']]},
            'status': 'finished' if source_record.status == 'DISCHARGED' else 'in-progress',
            'class': {'system': 'http://terminology.hl7.org/CodeSystem/v3-ActCode', 'code': 'IMP', 'display': 'inpatient encounter'},
            'subject': {'reference': f"Patient/{pat_res['id']}"},
            'period': {'start': source_record.admission_date.isoformat()},
        }
        if getattr(source_record, 'discharge_date', None):
            enc_res['period']['end'] = source_record.discharge_date.isoformat()
        entries.append(enc_res)
        encounter_ref = {'reference': f"Encounter/{enc_id}"}

        diag_text = (
            getattr(source_record, 'discharge_diagnosis', '')
            or getattr(source_record, 'initial_diagnosis', '')
            or getattr(source_record, 'provisional_diagnosis', '')
            or 'Inpatient Care'
        )
        cond_id = f"cond-ipd-{source_record.id}"
        entries.append({
            'resourceType': 'Condition',
            'id': cond_id,
            'meta': {'profile': [PROFILE_URLS['Condition']]},
            'clinicalStatus': {'coding': [{'system': 'http://terminology.hl7.org/CodeSystem/condition-clinical', 'code': 'resolved'}]},
            'code': {'text': diag_text},
            'subject': {'reference': f"Patient/{pat_res['id']}"},
            'encounter': encounter_ref,
        })
        summary_parts = []
        if getattr(source_record, 'discharge_condition', ''):
            summary_parts.append(f"Condition at Discharge: {source_record.discharge_condition}")
        if getattr(source_record, 'discharge_summary', ''):
            summary_parts.append(f"Hospital Course & Summary: {source_record.discharge_summary}")
        if getattr(source_record, 'follow_up_instructions', ''):
            summary_parts.append(f"Follow-up Instructions: {source_record.follow_up_instructions}")
        section_obj = {
            'title': 'Discharge Diagnosis & Hospital Course',
            'code': {'coding': [{'system': 'http://snomed.info/sct', 'code': '373942005', 'display': 'Discharge summary'}]},
            'entry': [{'reference': f"Condition/{cond_id}"}],
        }
        if summary_parts:
            import html as _html
            section_obj['text'] = {
                'status': 'generated',
                'div': '<div xmlns="http://www.w3.org/1999/xhtml">' + '<br/>'.join(_html.escape(p) for p in summary_parts) + '</div>',
            }
        sections.append(section_obj)

    # Root Composition resource (always first entry in DocumentBundle per NRCeS IG)
    comp_code = COMPOSITION_SNOMED_CODES[record_type]
    composition = {
        'resourceType': 'Composition',
        'id': comp_id,
        'meta': {'profile': [PROFILE_URLS[record_type]]},
        'status': 'final',
        'type': {'coding': [{'system': 'http://snomed.info/sct', 'code': comp_code['code'], 'display': comp_code['display']}]},
        'subject': {'reference': f"Patient/{pat_res['id']}"},
        'date': timestamp,
        'author': [author_ref],
        'title': comp_code['display'],
        'custodian': {'reference': f"Organization/{org_res['id']}"},
        'section': sections,
    }
    if encounter_ref:
        composition['encounter'] = encounter_ref

    all_resources = [composition] + entries
    bundle = {
        'resourceType': 'Bundle',
        'id': bundle_id,
        'meta': {'versionId': '1', 'lastUpdated': timestamp, 'profile': [PROFILE_URLS['DocumentBundle']]},
        'identifier': {'system': f'https://hms.aurahospital.org/{hospital.code}/fhir-bundles', 'value': bundle_id},
        'type': 'document',
        'timestamp': timestamp,
        'entry': [{'fullUrl': f"{r['resourceType']}/{r['id']}", 'resource': r} for r in all_resources],
    }
    return bundle


def validate_fhir_bundle(bundle: dict) -> tuple[bool, list[str]]:
    """
    Structural validator enforcing core NRCeS NDHM FHIR R4 DocumentBundle constraints.
    """
    errors = []
    if not isinstance(bundle, dict):
        return False, ['Bundle must be a JSON object.']
    if bundle.get('resourceType') != 'Bundle':
        errors.append("resourceType must be 'Bundle'.")
    if bundle.get('type') != 'document':
        errors.append("Bundle.type must be 'document'.")
    entries = bundle.get('entry') or []
    if not entries:
        errors.append('Bundle must contain at least one entry (Composition).')
        return False, errors

    first = entries[0].get('resource', {})
    if first.get('resourceType') != 'Composition':
        errors.append('First entry of an ABDM DocumentBundle must be a Composition resource.')
    else:
        for req_field in ('status', 'type', 'subject', 'date', 'author', 'title', 'custodian'):
            if not first.get(req_field):
                errors.append(f"Composition missing mandatory field '{req_field}'.")

    # Verify Patient and Organization exist in bundle
    resource_types = {e.get('resource', {}).get('resourceType') for e in entries}
    if 'Patient' not in resource_types:
        errors.append('DocumentBundle must include a Patient resource.')
    if 'Organization' not in resource_types:
        errors.append('DocumentBundle must include a custodian Organization resource.')

    return len(errors) == 0, errors
