import React, { useEffect, useRef, useState } from 'react';
import jsQR from 'jsqr';
import {
  ShieldCheck, QrCode, FileJson, UserCheck, Link2, CheckCircle2,
  XCircle, RefreshCw, Camera, Lock, Activity, FileText, Settings, Upload, Sparkles,
} from 'lucide-react';
import { abdmService } from '../../services/abdmService';
import api from '../../services/api';
import { useAuth } from '../../context/AuthContext';

type AbdmTab = 'dashboard' | 'registration' | 'verification' | 'qr_scanner' | 'health_records' | 'consents';

export const AbdmHubPage: React.FC = () => {
  const { role } = useAuth();
  const isAdmin = role === 'SUPER_ADMIN' || role === 'HOSPITAL_ADMIN';
  const [activeTab, setActiveTab] = useState<AbdmTab>(isAdmin ? 'dashboard' : 'registration');
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [successMsg, setSuccessMsg] = useState<string | null>(null);

  const [dashboard, setDashboard] = useState<any>(null);
  const [patients, setPatients] = useState<any[]>([]);
  const [mappings, setMappings] = useState<any[]>([]);
  const [consents, setConsents] = useState<any[]>([]);
  const [exchanges, setExchanges] = useState<any[]>([]);

  // Link ABHA Form
  const [linkForm, setLinkForm] = useState({
    patient_id: '',
    abha_number: '',
    abha_address: '',
    patient_authorized: false,
  });

  // QR Scanner state
  const videoRef = useRef<HTMLVideoElement | null>(null);
  const canvasRef = useRef<HTMLCanvasElement | null>(null);
  const scanRafRef = useRef<number | null>(null);
  const fileInputRef = useRef<HTMLInputElement | null>(null);
  const [cameraActive, setCameraActive] = useState(false);
  const [scanStatus, setScanStatus] = useState<string>('');
  const [qrInput, setQrInput] = useState('');
  const [qrResult, setQrResult] = useState<any>(null);

  // FHIR R4 Generator state
  const [fhirPatientId, setFhirPatientId] = useState('');
  const [fhirType, setFhirType] = useState('OPConsultRecord');
  const [fhirOutput, setFhirOutput] = useState<any>(null);

  // Consent creation state
  const [consentForm, setConsentForm] = useState({
    patient_id: '',
    purpose: 'CAREMGT',
    requested_by: '',
  });

  // Config update state
  const [configForm, setConfigForm] = useState({
    environment: 'SANDBOX',
    client_identifier: '',
    client_secret: '',
    hip_id: '',
    hiu_id: '',
    bridge_id: '',
  });

  const loadData = async () => {
    setLoading(true);
    setError(null);
    try {
      const [dash, maps, cons, exch, patRes] = await Promise.all([
        abdmService.getDashboard(),
        abdmService.getMappings(),
        abdmService.getConsents(),
        abdmService.getExchanges(),
        api.get('/core/patients/').then((r) => r.data?.results || r.data || []),
      ]);
      setDashboard(dash);
      setMappings(maps);
      setConsents(cons);
      setExchanges(exch);
      setPatients(Array.isArray(patRes) ? patRes : []);
      if (dash?.config) {
        setConfigForm((prev) => ({
          ...prev,
          environment: dash.config.environment || 'SANDBOX',
          client_identifier: dash.config.client_identifier || '',
          hip_id: dash.config.hip_id || '',
          hiu_id: dash.config.hiu_id || '',
          bridge_id: dash.config.bridge_id || '',
        }));
      }
    } catch (err: any) {
      setError(err.response?.data?.error || err.userMessage || 'Unable to load ABDM workspace.');
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    loadData();
    return () => stopCamera();
  }, []);

  const stopCamera = () => {
    if (scanRafRef.current !== null) {
      cancelAnimationFrame(scanRafRef.current);
      scanRafRef.current = null;
    }
    if (videoRef.current?.srcObject) {
      const tracks = (videoRef.current.srcObject as MediaStream).getTracks();
      tracks.forEach((t) => t.stop());
      videoRef.current.srcObject = null;
    }
    setCameraActive(false);
    setScanStatus('');
  };

  const handleScanQr = async (payloadOverride?: string) => {
    const raw = (payloadOverride !== undefined ? payloadOverride : qrInput).trim();
    if (!raw) {
      setError('Please scan an ABHA QR code or paste an ABHA QR JSON payload first.');
      return;
    }
    setError(null);
    setSuccessMsg(null);
    setQrResult(null);
    try {
      const res = await abdmService.scanAbhaQr(raw);
      setQrResult(res);
      setSuccessMsg('ABHA QR code decoded and validated successfully.');
    } catch (err: any) {
      setError(
        err.response?.data?.error ||
          'QR code detected, but it is not a valid ABHA QR JSON payload. Ensure you are scanning an official ABHA card QR.'
      );
    }
  };

  const runQrScanLoop = () => {
    const video = videoRef.current;
    const canvas = canvasRef.current;
    if (!video || !canvas) return;

    if (video.readyState === video.HAVE_ENOUGH_DATA && video.videoWidth > 0 && video.videoHeight > 0) {
      canvas.width = video.videoWidth;
      canvas.height = video.videoHeight;
      const ctx = canvas.getContext('2d', { willReadFrequently: true });
      if (ctx) {
        ctx.drawImage(video, 0, 0, canvas.width, canvas.height);
        const imageData = ctx.getImageData(0, 0, canvas.width, canvas.height);
        const decoded = jsQR(imageData.data, imageData.width, imageData.height, {
          inversionAttempts: 'attemptBoth',
        });
        if (decoded && decoded.data) {
          setQrInput(decoded.data);
          setScanStatus('QR code detected! Validating...');
          stopCamera();
          handleScanQr(decoded.data);
          return;
        }
      }
    }
    scanRafRef.current = requestAnimationFrame(runQrScanLoop);
  };

  const startCamera = async () => {
    setError(null);
    setSuccessMsg(null);
    try {
      const stream = await navigator.mediaDevices.getUserMedia({
        video: { facingMode: 'environment' },
      });
      if (videoRef.current) {
        videoRef.current.srcObject = stream;
        await videoRef.current.play();
      }
      setCameraActive(true);
      setScanStatus('Scanning live video — hold an ABHA QR code steady inside the frame...');
      scanRafRef.current = requestAnimationFrame(runQrScanLoop);
    } catch {
      setError('Camera permission denied or unavailable. Use Upload QR Image or paste ABHA QR JSON below.');
    }
  };

  const handleUploadQrImage = (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0];
    if (!file) return;
    setError(null);
    setSuccessMsg(null);

    const reader = new FileReader();
    reader.onload = () => {
      const img = new Image();
      img.onload = () => {
        const canvas = canvasRef.current || document.createElement('canvas');
        canvas.width = img.width;
        canvas.height = img.height;
        const ctx = canvas.getContext('2d');
        if (!ctx) return;
        ctx.drawImage(img, 0, 0);
        const imageData = ctx.getImageData(0, 0, canvas.width, canvas.height);
        const decoded = jsQR(imageData.data, imageData.width, imageData.height, {
          inversionAttempts: 'attemptBoth',
        });
        if (decoded && decoded.data) {
          setQrInput(decoded.data);
          handleScanQr(decoded.data);
        } else {
          setError('No QR code could be detected in the uploaded image. Try a clearer crop of the QR code.');
        }
      };
      img.src = String(reader.result);
    };
    reader.readAsDataURL(file);
    e.target.value = '';
  };

  const handleLoadSampleAbhaQr = () => {
    const sample = JSON.stringify({
      hidn: '12-3456-7890-1234',
      hid: 'riya.sharma@sbx',
      name: 'Riya Sharma',
      gender: 'F',
      dob: '15-08-1995',
    });
    setQrInput(sample);
    handleScanQr(sample);
  };

  const handleLinkAbha = async (e: React.FormEvent) => {
    e.preventDefault();
    setError(null);
    setSuccessMsg(null);
    try {
      await abdmService.linkPatientAbha(linkForm);
      setSuccessMsg('ABHA identity linked to patient record (status: UNVERIFIED until official ABDM OTP/gateway verification).');
      setLinkForm({ patient_id: '', abha_number: '', abha_address: '', patient_authorized: false });
      await loadData();
    } catch (err: any) {
      setError(err.response?.data?.error || 'Failed to link ABHA.');
    }
  };

  const handleGenerateFhir = async () => {
    if (!fhirPatientId) return;
    setError(null);
    try {
      const res = await abdmService.generateFhirBundle(fhirPatientId, fhirType);
      setFhirOutput(res);
    } catch (err: any) {
      setError(err.response?.data?.error || 'Unable to generate FHIR R4 bundle.');
    }
  };

  const handleCreateConsent = async (e: React.FormEvent) => {
    e.preventDefault();
    setError(null);
    try {
      await abdmService.createConsent(consentForm);
      setSuccessMsg('ABDM Consent Request recorded.');
      setConsentForm({ patient_id: '', purpose: 'CAREMGT', requested_by: '' });
      await loadData();
    } catch (err: any) {
      setError(err.response?.data?.error || 'Failed to create consent request.');
    }
  };

  const handleConsentAction = async (id: string, action: 'GRANT' | 'DENY' | 'REVOKE') => {
    setError(null);
    await abdmService.actOnConsent(id, action);
    await loadData();
  };

  const handleSaveConfig = async (e: React.FormEvent) => {
    e.preventDefault();
    setError(null);
    try {
      await abdmService.updateConfig(configForm);
      setSuccessMsg('ABDM integration credentials encrypted and saved.');
      setConfigForm((prev) => ({ ...prev, client_secret: '' }));
      await loadData();
    } catch (err: any) {
      setError(err.response?.data?.error || 'Unable to save ABDM configuration.');
    }
  };

  const metrics = dashboard?.metrics || {};

  return (
    <div className="p-4 sm:p-6 max-w-7xl mx-auto space-y-6">
      <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3 border-b border-slate-200 pb-4">
        <div>
          <div className="flex items-center gap-2 mb-1">
            <span className="px-2.5 py-0.5 rounded-full text-[11px] font-bold bg-cyan-50 text-cyan-800 border border-cyan-200">
              ABDM v3 &bull; NRCeS FHIR R4
            </span>
            <span className="text-xs text-slate-500">Ayushman Bharat Digital Mission</span>
          </div>
          <h1 className="text-2xl font-bold text-slate-900 flex items-center gap-2.5">
            <ShieldCheck className="w-7 h-7 text-cyan-600" />
            ABHA &amp; ABDM Management Hub
          </h1>
          <p className="text-xs sm:text-sm text-slate-500 mt-0.5">
            ABHA Registration, Verification, QR Scanning, Consent Manager (HIE-CM), and FHIR R4 Health Record Exchange.
          </p>
        </div>
        <button onClick={loadData} className="px-3 py-1.5 rounded-xl border border-slate-300 text-xs font-semibold text-slate-700 hover:bg-slate-50 inline-flex items-center gap-1.5 self-start">
          <RefreshCw className="w-3.5 h-3.5" /> Refresh
        </button>
      </div>

      {/* Sub-navigation */}
      <div className="flex flex-wrap gap-2 border-b border-slate-200 pb-3">
        {[
          ...(isAdmin ? [{ id: 'dashboard', label: 'ABDM Dashboard & Config', icon: Activity }] : []),
          { id: 'registration', label: 'ABHA Registration & Linking', icon: Link2 },
          { id: 'verification', label: 'ABHA Verification', icon: UserCheck },
          { id: 'qr_scanner', label: 'ABHA QR Scanner', icon: QrCode },
          ...(isAdmin
            ? [
                { id: 'health_records', label: 'Health Records (FHIR R4)', icon: FileJson },
                { id: 'consents', label: 'Consent Management', icon: Lock },
              ]
            : []),
        ].map((t) => {
          const Icon = t.icon;
          return (
            <button
              key={t.id}
              onClick={() => setActiveTab(t.id as AbdmTab)}
              className={`px-3.5 py-2 rounded-xl text-xs font-bold inline-flex items-center gap-1.5 transition ${
                activeTab === t.id ? 'bg-cyan-600 text-white shadow-xs' : 'bg-white text-slate-600 border border-slate-200 hover:bg-slate-50'
              }`}
            >
              <Icon className="w-3.5 h-3.5" /> {t.label}
            </button>
          );
        })}
      </div>

      {error && <div className="p-3.5 rounded-xl bg-rose-50 border border-rose-200 text-rose-800 text-xs font-semibold">{error}</div>}
      {successMsg && <div className="p-3.5 rounded-xl bg-emerald-50 border border-emerald-200 text-emerald-800 text-xs font-semibold">{successMsg}</div>}
      {loading && <div className="text-xs text-slate-500">Loading ABDM integration state...</div>}

      {/* 1. DASHBOARD & CONFIG */}
      {!loading && activeTab === 'dashboard' && (
        <div className="space-y-6">
          <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-4">
            {[
              { label: 'Linked ABHA Accounts', val: metrics.total_abha_mappings ?? 0, sub: `${metrics.verified_abha_count ?? 0} Official ABDM Verified` },
              { label: 'Active Consents', val: metrics.active_consents ?? 0, sub: `${metrics.pending_consents ?? 0} Pending • ${metrics.revoked_consents ?? 0} Revoked` },
              { label: 'FHIR Record Exchanges', val: metrics.total_exchanges ?? 0, sub: `${metrics.completed_exchanges ?? 0} Completed` },
              { label: 'Gateway Environment', val: dashboard?.config?.environment || 'SANDBOX', sub: dashboard?.config?.integration_status || 'NOT_CONFIGURED' },
            ].map((c, i) => (
              <div key={i} className="bg-white rounded-2xl border border-slate-200 p-5 shadow-xs">
                <div className="text-xs font-bold text-slate-500">{c.label}</div>
                <div className="text-2xl font-extrabold text-slate-900 mt-1">{c.val}</div>
                <div className="text-[11px] text-slate-500 mt-1">{c.sub}</div>
              </div>
            ))}
          </div>

          {isAdmin && (
          <form onSubmit={handleSaveConfig} className="bg-white rounded-2xl border border-slate-200 p-5 shadow-xs space-y-4">
            <h3 className="text-sm font-bold text-slate-900 flex items-center gap-2">
              <Settings className="w-4 h-4 text-cyan-600" /> Hospital ABDM Gateway Credentials (Encrypted at Rest)
            </h3>
            <div className="grid grid-cols-1 sm:grid-cols-3 gap-3">
              <select value={configForm.environment} onChange={(e) => setConfigForm({ ...configForm, environment: e.target.value })}
                className="px-3 py-2 rounded-xl border border-slate-300 text-xs bg-white">
                <option value="SANDBOX">ABDM Sandbox (sbx)</option>
                <option value="PRODUCTION">ABDM Production (abdm)</option>
              </select>
              <input placeholder="ABDM Client ID" value={configForm.client_identifier} onChange={(e) => setConfigForm({ ...configForm, client_identifier: e.target.value })}
                className="px-3 py-2 rounded-xl border border-slate-300 text-xs" />
              <input type="password" placeholder="ABDM Client Secret (leave blank to keep)" value={configForm.client_secret} onChange={(e) => setConfigForm({ ...configForm, client_secret: e.target.value })}
                className="px-3 py-2 rounded-xl border border-slate-300 text-xs" />
              <input placeholder="HIP Facility ID (HFR)" value={configForm.hip_id} onChange={(e) => setConfigForm({ ...configForm, hip_id: e.target.value })}
                className="px-3 py-2 rounded-xl border border-slate-300 text-xs" />
              <input placeholder="HIU ID" value={configForm.hiu_id} onChange={(e) => setConfigForm({ ...configForm, hiu_id: e.target.value })}
                className="px-3 py-2 rounded-xl border border-slate-300 text-xs" />
              <input placeholder="Bridge ID" value={configForm.bridge_id} onChange={(e) => setConfigForm({ ...configForm, bridge_id: e.target.value })}
                className="px-3 py-2 rounded-xl border border-slate-300 text-xs" />
            </div>
            <button type="submit" className="px-4 py-2 rounded-xl bg-cyan-600 hover:bg-cyan-700 text-white text-xs font-semibold">
              Save Encrypted ABDM Config
            </button>
          </form>
          )}
        </div>
      )}

      {/* 2. REGISTRATION & LINKING */}
      {!loading && activeTab === 'registration' && (
        <form onSubmit={handleLinkAbha} className="bg-white rounded-2xl border border-slate-200 p-6 shadow-xs space-y-4 max-w-2xl">
          <h3 className="text-base font-bold text-slate-900">Link Existing ABHA to HMS Patient</h3>
          <p className="text-xs text-slate-500">
            Aadhaar numbers and OTPs are never stored. Patient authorization is required before linking.
          </p>
          <div className="space-y-3">
            <div>
              <label className="block text-xs font-semibold text-slate-700 mb-1">Select HMS Patient *</label>
              <select required value={linkForm.patient_id} onChange={(e) => setLinkForm({ ...linkForm, patient_id: e.target.value })}
                className="w-full px-3 py-2 rounded-xl border border-slate-300 text-xs bg-white">
                <option value="">-- Choose Patient --</option>
                {patients.map((p) => (
                  <option key={p.id} value={p.id}>{p.medical_record_number} — {p.user_profile?.first_name} {p.user_profile?.last_name}</option>
                ))}
              </select>
            </div>
            <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
              <div>
                <label className="block text-xs font-semibold text-slate-700 mb-1">14-Digit ABHA Number</label>
                <input placeholder="XX-XXXX-XXXX-XXXX" value={linkForm.abha_number} onChange={(e) => setLinkForm({ ...linkForm, abha_number: e.target.value })}
                  className="w-full px-3 py-2 rounded-xl border border-slate-300 text-xs" />
              </div>
              <div>
                <label className="block text-xs font-semibold text-slate-700 mb-1">ABHA Address</label>
                <input placeholder="name@sbx or name@abdm" value={linkForm.abha_address} onChange={(e) => setLinkForm({ ...linkForm, abha_address: e.target.value })}
                  className="w-full px-3 py-2 rounded-xl border border-slate-300 text-xs" />
              </div>
            </div>
            <label className="flex items-center gap-2 text-xs text-slate-700 pt-1">
              <input type="checkbox" checked={linkForm.patient_authorized} onChange={(e) => setLinkForm({ ...linkForm, patient_authorized: e.target.checked })} />
              <span>I confirm explicit patient authorization was obtained prior to linking their ABHA identity.</span>
            </label>
          </div>
          <button type="submit" className="px-5 py-2 rounded-xl bg-cyan-600 hover:bg-cyan-700 text-white text-xs font-semibold">
            Link ABHA Identity
          </button>
        </form>
      )}

      {/* 3. VERIFICATION LIST */}
      {!loading && activeTab === 'verification' && (
        <div className="bg-white rounded-2xl border border-slate-200 overflow-x-auto shadow-xs">
          <table className="w-full text-xs text-left">
            <thead className="bg-slate-50 border-b border-slate-200 text-slate-600 uppercase text-[10px]">
              <tr>
                <th className="p-3">Patient</th>
                <th className="p-3">MRN</th>
                <th className="p-3">Masked ABHA</th>
                <th className="p-3">ABHA Address</th>
                <th className="p-3">Method</th>
                <th className="p-3">Verification Status</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100">
              {mappings.map((m) => (
                <tr key={m.id}>
                  <td className="p-3 font-bold text-slate-900">{m.patient_name}</td>
                  <td className="p-3 font-mono">{m.patient_mrn}</td>
                  <td className="p-3 font-mono">{m.abha_number_masked || '—'}</td>
                  <td className="p-3">{m.abha_address || '—'}</td>
                  <td className="p-3">{m.verification_method}</td>
                  <td className="p-3">
                    <span className={`px-2 py-0.5 rounded-full text-[10px] font-bold ${
                      m.verification_status === 'VERIFIED' || m.verification_status === 'LINKED'
                        ? 'bg-emerald-50 text-emerald-700' : 'bg-amber-50 text-amber-700'
                    }`}>{m.verification_status}</span>
                  </td>
                </tr>
              ))}
              {mappings.length === 0 && <tr><td colSpan={6} className="p-6 text-center text-slate-500">No ABHA mappings yet.</td></tr>}
            </tbody>
          </table>
        </div>
      )}

      {/* 4. ABHA QR SCANNER */}
      {!loading && activeTab === 'qr_scanner' && (
        <div className="grid grid-cols-1 lg:grid-cols-2 gap-6">
          <div className="bg-white rounded-2xl border border-slate-200 p-5 shadow-xs space-y-4">
            <h3 className="text-sm font-bold text-slate-900 flex items-center gap-2">
              <Camera className="w-4 h-4 text-cyan-600" /> Scan ABHA QR Code
            </h3>
            <div className="aspect-video bg-slate-900 rounded-xl overflow-hidden flex items-center justify-center relative">
              <video ref={videoRef} className="w-full h-full object-cover" muted playsInline />
              <canvas ref={canvasRef} className="hidden" />
              {cameraActive && (
                <>
                  <div className="absolute inset-0 pointer-events-none flex items-center justify-center">
                    <div className="w-44 h-44 border-2 border-cyan-400 rounded-2xl shadow-[0_0_0_9999px_rgba(15,23,42,0.35)]" />
                  </div>
                  <div className="absolute bottom-3 left-3 right-3 text-center">
                    <span className="inline-block px-3 py-1 rounded-full bg-slate-900/85 text-cyan-300 text-[11px] font-semibold">
                      {scanStatus || 'Scanning live video for ABHA QR code...'}
                    </span>
                  </div>
                </>
              )}
              {!cameraActive && (
                <span className="text-xs text-slate-400 px-4 text-center">
                  Camera inactive — click Start Camera, upload a QR image, or test with a sample ABHA QR
                </span>
              )}
            </div>
            <div className="flex flex-wrap items-center gap-2">
              {!cameraActive ? (
                <button type="button" onClick={startCamera} className="px-4 py-2 rounded-xl bg-cyan-600 hover:bg-cyan-700 text-white text-xs font-semibold inline-flex items-center gap-1.5">
                  <Camera className="w-3.5 h-3.5" /> Start Camera
                </button>
              ) : (
                <button type="button" onClick={stopCamera} className="px-4 py-2 rounded-xl bg-rose-600 hover:bg-rose-700 text-white text-xs font-semibold">
                  Stop Camera
                </button>
              )}
              <input
                ref={fileInputRef}
                type="file"
                accept="image/*"
                onChange={handleUploadQrImage}
                className="hidden"
              />
              <button
                type="button"
                onClick={() => fileInputRef.current?.click()}
                className="px-3.5 py-2 rounded-xl bg-white hover:bg-slate-50 border border-slate-300 text-slate-700 text-xs font-semibold inline-flex items-center gap-1.5"
              >
                <Upload className="w-3.5 h-3.5" /> Upload QR Image
              </button>
              <button
                type="button"
                onClick={handleLoadSampleAbhaQr}
                className="px-3.5 py-2 rounded-xl bg-cyan-50 hover:bg-cyan-100 border border-cyan-200 text-cyan-800 text-xs font-semibold inline-flex items-center gap-1.5"
              >
                <Sparkles className="w-3.5 h-3.5" /> Test Sample ABHA QR
              </button>
            </div>
            <div className="pt-2 border-t border-slate-200 space-y-2">
              <label className="block text-xs font-semibold text-slate-700">Manual / Scanned ABHA QR JSON Payload</label>
              <textarea rows={3} placeholder='{"hidn":"12-3456-7890-1234","hid":"patient@sbx","name":"Riya Sharma"}' value={qrInput} onChange={(e) => setQrInput(e.target.value)}
                className="w-full px-3 py-2 rounded-xl border border-slate-300 text-xs font-mono" />
              <button type="button" onClick={() => handleScanQr()} className="px-4 py-2 rounded-xl bg-slate-900 hover:bg-slate-800 text-white text-xs font-semibold">
                Validate QR via Backend
              </button>
            </div>
          </div>

          <div className="bg-white rounded-2xl border border-slate-200 p-5 shadow-xs space-y-3">
            <h3 className="text-sm font-bold text-slate-900">Resolved QR Identity</h3>
            {qrResult ? (
              <div className="space-y-3 text-xs">
                <div className="p-3.5 rounded-xl bg-slate-50 border border-slate-200 space-y-1.5">
                  <p><strong>Masked ABHA:</strong> <span className="font-mono">{qrResult.parsed_qr?.abha_number_masked || '—'}</span></p>
                  <p><strong>ABHA Address:</strong> {qrResult.parsed_qr?.abha_address || '—'}</p>
                  <p><strong>Name:</strong> {qrResult.parsed_qr?.name || '—'}</p>
                  <p><strong>Already Linked in Hospital:</strong> {qrResult.already_linked ? 'Yes' : 'No'}</p>
                </div>
                <p className="text-amber-700 bg-amber-50 p-2.5 rounded-lg border border-amber-200">
                  QR payload structure validated. Complete official ABDM verification before marking identity as verified.
                </p>
                {!qrResult.already_linked && (
                  <button
                    type="button"
                    onClick={() => {
                      let rawAbha = '';
                      try {
                        const parsed = JSON.parse(qrInput);
                        rawAbha = parsed.hidn || parsed.abhaNumber || '';
                      } catch {
                        rawAbha = '';
                      }
                      setLinkForm((prev) => ({
                        ...prev,
                        abha_number: rawAbha,
                        abha_address: qrResult.parsed_qr?.abha_address || '',
                      }));
                      setActiveTab('registration');
                    }}
                    className="px-4 py-2 rounded-xl bg-cyan-600 hover:bg-cyan-700 text-white text-xs font-semibold inline-flex items-center gap-1.5"
                  >
                    <Link2 className="w-3.5 h-3.5" /> Link This ABHA to Patient
                  </button>
                )}
              </div>
            ) : (
              <p className="text-xs text-slate-500">Scan a live ABHA QR code, upload a QR image, or click &ldquo;Test Sample ABHA QR&rdquo; to inspect and confirm patient identity.</p>
            )}
          </div>
        </div>
      )}

      {/* 5. HEALTH RECORDS (FHIR R4) */}
      {!loading && activeTab === 'health_records' && (
        <div className="space-y-4">
          <div className="bg-white rounded-2xl border border-slate-200 p-5 shadow-xs flex flex-wrap items-end gap-3">
            <div>
              <label className="block text-xs font-semibold text-slate-700 mb-1">Patient</label>
              <select value={fhirPatientId} onChange={(e) => setFhirPatientId(e.target.value)}
                className="px-3 py-2 rounded-xl border border-slate-300 text-xs bg-white min-w-[220px]">
                <option value="">-- Select Patient --</option>
                {patients.map((p) => (
                  <option key={p.id} value={p.id}>{p.medical_record_number} — {p.user_profile?.first_name} {p.user_profile?.last_name}</option>
                ))}
              </select>
            </div>
            <div>
              <label className="block text-xs font-semibold text-slate-700 mb-1">NRCeS FHIR R4 Document Profile</label>
              <select value={fhirType} onChange={(e) => setFhirType(e.target.value)}
                className="px-3 py-2 rounded-xl border border-slate-300 text-xs bg-white">
                <option value="OPConsultRecord">OPConsultRecord (OP Consultation)</option>
                <option value="PrescriptionRecord">PrescriptionRecord (Digital Prescription)</option>
                <option value="DiagnosticReportRecord">DiagnosticReportRecord (Lab / Radiology)</option>
                <option value="DischargeSummaryRecord">DischargeSummaryRecord (IPD Discharge)</option>
              </select>
            </div>
            <button onClick={handleGenerateFhir} disabled={!fhirPatientId}
              className="px-4 py-2 rounded-xl bg-cyan-600 hover:bg-cyan-700 text-white text-xs font-semibold disabled:opacity-50">
              Generate &amp; Validate FHIR R4 Bundle
            </button>
          </div>

          {fhirOutput && (
            <div className="bg-white rounded-2xl border border-slate-200 p-5 shadow-xs space-y-3">
              <div className="flex items-center justify-between">
                <span className="text-xs font-bold text-slate-900 flex items-center gap-1.5">
                  <FileText className="w-4 h-4 text-cyan-600" /> Validated NRCeS DocumentBundle
                </span>
                <span className={`px-2.5 py-0.5 rounded-full text-[10px] font-bold ${fhirOutput.valid ? 'bg-emerald-50 text-emerald-700' : 'bg-rose-50 text-rose-700'}`}>
                  {fhirOutput.valid ? 'FHIR R4 VALID' : 'VALIDATION ERRORS'}
                </span>
              </div>
              <pre className="bg-slate-900 text-emerald-300 p-4 rounded-xl text-[11px] overflow-x-auto max-h-96">
                {JSON.stringify(fhirOutput.bundle, null, 2)}
              </pre>
            </div>
          )}
        </div>
      )}

      {/* 6. CONSENT MANAGEMENT */}
      {!loading && activeTab === 'consents' && (
        <div className="space-y-6">
          <form onSubmit={handleCreateConsent} className="bg-white rounded-2xl border border-slate-200 p-5 shadow-xs flex flex-wrap items-end gap-3">
            <div>
              <label className="block text-xs font-semibold text-slate-700 mb-1">Patient *</label>
              <select required value={consentForm.patient_id} onChange={(e) => setConsentForm({ ...consentForm, patient_id: e.target.value })}
                className="px-3 py-2 rounded-xl border border-slate-300 text-xs bg-white min-w-[200px]">
                <option value="">-- Select Patient --</option>
                {patients.map((p) => (
                  <option key={p.id} value={p.id}>{p.medical_record_number} — {p.user_profile?.first_name} {p.user_profile?.last_name}</option>
                ))}
              </select>
            </div>
            <div>
              <label className="block text-xs font-semibold text-slate-700 mb-1">Purpose</label>
              <select value={consentForm.purpose} onChange={(e) => setConsentForm({ ...consentForm, purpose: e.target.value })}
                className="px-3 py-2 rounded-xl border border-slate-300 text-xs bg-white">
                <option value="CAREMGT">Care Management (CAREMGT)</option>
                <option value="PATRQT">Self Requested (PATRQT)</option>
                <option value="BTG">Break the Glass (BTG)</option>
              </select>
            </div>
            <div>
              <label className="block text-xs font-semibold text-slate-700 mb-1">Requesting Provider</label>
              <input placeholder="Dr. Name / Clinic" value={consentForm.requested_by} onChange={(e) => setConsentForm({ ...consentForm, requested_by: e.target.value })}
                className="px-3 py-2 rounded-xl border border-slate-300 text-xs" />
            </div>
            <button type="submit" className="px-4 py-2 rounded-xl bg-cyan-600 hover:bg-cyan-700 text-white text-xs font-semibold">
              Initiate Consent Request
            </button>
          </form>

          <div className="bg-white rounded-2xl border border-slate-200 overflow-x-auto shadow-xs">
            <table className="w-full text-xs text-left">
              <thead className="bg-slate-50 border-b border-slate-200 text-slate-600 uppercase text-[10px]">
                <tr>
                  <th className="p-3">Consent Request ID</th>
                  <th className="p-3">Patient</th>
                  <th className="p-3">Requesting Provider</th>
                  <th className="p-3">Purpose / HI Types</th>
                  <th className="p-3">Expiry</th>
                  <th className="p-3">Status</th>
                  <th className="p-3 text-right">Actions</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {consents.map((c) => (
                  <tr key={c.id}>
                    <td className="p-3 font-mono text-[11px]">{c.consent_request_id.slice(0, 12)}...</td>
                    <td className="p-3 font-bold">{c.patient_name}</td>
                    <td className="p-3">{c.requested_by}</td>
                    <td className="p-3">{c.purpose}<br /><span className="text-[10px] text-slate-500">{(c.hi_types || []).join(', ')}</span></td>
                    <td className="p-3 text-slate-600">{new Date(c.expiry_at).toLocaleDateString()}</td>
                    <td className="p-3 font-bold">{c.consent_status}</td>
                    <td className="p-3 text-right space-x-1.5">
                      {c.consent_status === 'REQUESTED' && (
                        <>
                          <button onClick={() => handleConsentAction(c.id, 'GRANT')} className="px-2 py-1 rounded bg-emerald-600 text-white text-[10px] font-semibold inline-flex items-center gap-1">
                            <CheckCircle2 className="w-3 h-3" /> Grant
                          </button>
                          <button onClick={() => handleConsentAction(c.id, 'DENY')} className="px-2 py-1 rounded bg-rose-600 text-white text-[10px] font-semibold inline-flex items-center gap-1">
                            <XCircle className="w-3 h-3" /> Deny
                          </button>
                        </>
                      )}
                      {c.consent_status === 'GRANTED' && (
                        <button onClick={() => handleConsentAction(c.id, 'REVOKE')} className="px-2 py-1 rounded border border-rose-300 text-rose-700 text-[10px] font-semibold">
                          Revoke
                        </button>
                      )}
                    </td>
                  </tr>
                ))}
                {consents.length === 0 && <tr><td colSpan={7} className="p-6 text-center text-slate-500">No consent records found.</td></tr>}
              </tbody>
            </table>
          </div>
        </div>
      )}
    </div>
  );
};
