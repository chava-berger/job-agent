export type Lang = "he" | "en";
export type Tone = "professional" | "friendly" | "confident";

export interface Experience { title: string; company: string; location: string; start: string; end: string; bullets: string[] }
export interface Education { degree: string; institution: string; start: string; end: string; details: string }
export interface LanguageSkill { name: string; level: string }
export interface ProfileData {
  contact: { full_name: string; email: string; phone: string; location: string; links: string[] };
  headline: string;
  summary: string;
  experience: Experience[];
  education: Education[];
  skills: string[];
  languages: LanguageSkill[];
}
export interface ProfileOut { data: ProfileData; language: Lang; source_filename: string | null; updated_at: string | null; extraction_method: string | null }
export interface JobOut { id: number; title: string; company: string; url: string; language: Lang; created_at: string }
export interface MatchReport { job_id: number; score: number; matched_keywords: string[]; missing_keywords: string[]; skills_gap: string[]; suggestions: string[]; method: string }
export interface DocumentOut {
  id: number; job_id: number | null; kind: "resume" | "cover_letter"; language: Lang; tone: string | null;
  title: string; content: Record<string, unknown>; warnings: string[]; method: string; created_at: string;
}
export interface Health { status: string; ai: boolean; provider: "anthropic" | "gemini" | null; models: { writing: string; scoring: string } }

export async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const res = await fetch(path, init);
  if (!res.ok) {
    let detail = `שגיאה ${res.status}`;
    try {
      const body = await res.json();
      if (typeof body.detail === "string") detail = body.detail;
    } catch { /* not json */ }
    throw new Error(detail);
  }
  return res.status === 204 ? (undefined as T) : res.json();
}

const json = (method: string, body: unknown): RequestInit => ({
  method, headers: { "Content-Type": "application/json" }, body: JSON.stringify(body),
});

export const api = {
  health: () => request<Health>("/api/health"),
  getProfile: () => request<ProfileOut>("/api/profile"),
  uploadResume: (file: File) => {
    const fd = new FormData();
    fd.append("file", file);
    return request<ProfileOut>("/api/profile/upload", { method: "POST", body: fd });
  },
  saveProfile: (data: ProfileData, language: Lang) => request<ProfileOut>("/api/profile", json("PUT", { data, language })),
  translateProfile: (target_language: Lang) => request<DocumentOut>("/api/profile/translate", json("POST", { target_language })),
  createJob: (job: { title: string; company: string; description: string; url?: string }) => request<JobOut>("/api/jobs", json("POST", job)),
  listJobs: () => request<JobOut[]>("/api/jobs"),
  match: (jobId: number) => request<MatchReport>(`/api/jobs/${jobId}/match`, { method: "POST" }),
  tailorResume: (jobId: number, language?: Lang) => request<DocumentOut>(`/api/jobs/${jobId}/resume`, json("POST", { language })),
  coverLetter: (jobId: number, tone: Tone, language?: Lang) => request<DocumentOut>(`/api/jobs/${jobId}/cover-letter`, json("POST", { tone, language })),
  listDocuments: () => request<DocumentOut[]>("/api/documents"),
  updateDocument: (id: number, content: Record<string, unknown>) => request<DocumentOut>(`/api/documents/${id}`, json("PUT", { content })),
  deleteDocument: (id: number) => request<void>(`/api/documents/${id}`, { method: "DELETE" }),
  exportUrl: (id: number, format: "pdf" | "docx" | "html") => `/api/documents/${id}/export?format=${format}`,
};

export const TONES: { value: Tone; label: string }[] = [
  { value: "professional", label: "מקצועי" },
  { value: "friendly", label: "ידידותי" },
  { value: "confident", label: "בטוח בעצמו" },
];

export const emptyProfile = (): ProfileData => ({
  contact: { full_name: "", email: "", phone: "", location: "", links: [] },
  headline: "", summary: "", experience: [], education: [], skills: [], languages: [],
});

// ------------------------------------------------------------------ phase 2: search

export type WorkMode = "remote" | "hybrid" | "onsite";
export type EmploymentType = "full_time" | "part_time" | "contract" | "internship" | "temporary";
export type Seniority = "entry" | "junior" | "mid" | "senior" | "lead" | "manager";
export type SourceKind = "comeet" | "greenhouse" | "lever";
export type JobStatus = "new" | "interested" | "not_relevant";

export interface SearchPreferences {
  roles: string[]; locations: string[]; work_modes: WorkMode[]; employment_types: EmploymentType[];
  seniority: Seniority[]; min_salary: number | null; include_companies: string[]; exclude_companies: string[];
  exclude_keywords: string[]; min_score: number; daily_application_limit: number; applications_paused: boolean;
  auto_documents_min_score: number | null;
  auto_documents_tone: Tone; digest_enabled: boolean;
  israel_only: boolean; discover_catalog: boolean; discover_web: boolean; auto_apply: boolean; auto_apply_min_score: number | null;
}
export interface SourceIn { kind: SourceKind; name: string; identifier: string; token: string; enabled: boolean }
export type SourceOrigin = "manual" | "catalog" | "web";
export interface SourceOut extends SourceIn { id: number; origin: SourceOrigin; last_scan_at: string | null; last_error: string }
export interface BoardJob {
  id: number; title: string; company: string; url: string; location: string; work_mode: string;
  employment_type: string; source: string; posted_at: string | null; created_at: string; status: JobStatus;
  score: number | null; pros: string[]; cons: string[]; score_method: string; filtered_out: string; document_ids: number[];
  application_status: AppStatus | "sent_before" | "";
}
export interface ScanSourceDetail { name: string; kind: string; fetched: number; new: number; duplicates: number; error: string }
export interface ScanStats {
  sources?: number; fetched?: number; new?: number; duplicates?: number; filtered?: number; scored?: number;
  ai_scored?: number; documents?: number; visible?: number; low_score?: number; per_source?: ScanSourceDetail[];
  discovery?: {
    catalog?: { probed: number; found: number; errors?: number };
    web?: { ran: boolean; urls: number; found: number; error: string; skipped?: string };
    error?: string;
  };
  auto_apply?: { approved: number; remaining: number; error: string };
  phase?: "discover" | "fetch" | "score"; sources_total?: number;
}
export interface ScanRun { id: number; trigger: string; started_at: string; finished_at: string | null; stats: ScanStats; errors: string[] }
export interface NotificationOut { id: number; kind: string; title: string; body: string; channels: string[]; errors: string[]; created_at: string }

export const searchApi = {
  getPreferences: () => request<SearchPreferences>("/api/preferences"),
  savePreferences: (p: SearchPreferences) => request<SearchPreferences>("/api/preferences", json("PUT", p)),
  listSources: () => request<SourceOut[]>("/api/sources"),
  addSource: (s: SourceIn) => request<SourceOut>("/api/sources", json("POST", s)),
  updateSource: (id: number, s: SourceIn) => request<SourceOut>(`/api/sources/${id}`, json("PUT", s)),
  deleteSource: (id: number) => request<void>(`/api/sources/${id}`, { method: "DELETE" }),
  testSource: (id: number) => request<{ count: number; sample: string[] }>(`/api/sources/${id}/test`, { method: "POST" }),
  startScan: (discoverNow = false) => request<{ status: string }>(`/api/scan?discover_now=${discoverNow}`, { method: "POST" }),
  scanRuns: () => request<ScanRun[]>("/api/scan/runs"),
  resetBoard: () => request<{ jobs: number; applications: number; documents: number; scans: number; kept_sent: number }>("/api/board/reset", { method: "POST" }),
  board: (status: JobStatus | "all", showHidden: boolean) => request<BoardJob[]>(`/api/board?status=${status}&show_hidden=${showHidden}`),
  setStatus: (jobId: number, status: JobStatus) => request<JobOut>(`/api/jobs/${jobId}/status`, json("PATCH", { status })),
  sendDigest: () => request<NotificationOut>("/api/digest", { method: "POST" }),
  notifications: () => request<NotificationOut[]>("/api/notifications"),
  getDocument: (id: number) => request<DocumentOut>(`/api/documents/${id}`),
};

export const WORK_MODES: { value: WorkMode; label: string }[] = [
  { value: "remote", label: "מהבית" }, { value: "hybrid", label: "היברידי" }, { value: "onsite", label: "מהמשרד" },
];
export const EMPLOYMENT_TYPES: { value: EmploymentType; label: string }[] = [
  { value: "full_time", label: "משרה מלאה" }, { value: "part_time", label: "משרה חלקית" },
  { value: "contract", label: "פרילנס/חוזה" }, { value: "internship", label: "סטודנט/התמחות" }, { value: "temporary", label: "זמנית" },
];
export const SENIORITY: { value: Seniority; label: string }[] = [
  { value: "entry", label: "ללא ניסיון" }, { value: "junior", label: "ג'וניור" }, { value: "mid", label: "ביניים" },
  { value: "senior", label: "בכיר" }, { value: "lead", label: "ראש צוות" }, { value: "manager", label: "ניהול" },
];
export const SOURCE_KINDS: { value: SourceKind; label: string; idHelp: string; needsToken?: boolean }[] = [
  { value: "comeet", label: "Comeet", idHelp: "מזהה החברה (UID, למשל 12.ABC) או כתובת עמוד המשרות", needsToken: true },
  { value: "greenhouse", label: "Greenhouse", idHelp: "שם הלוח, או כתובת boards.greenhouse.io/<שם>" },
  { value: "lever", label: "Lever", idHelp: "שם החברה, או כתובת jobs.lever.co/<שם>" },
];

// ------------------------------------------------------------------ phase 3: applications

export type AppStatus = "pending" | "approved" | "submitting" | "unconfirmed" | "needs_input" | "tested" | "manual" | "failed"
  | "sent" | "viewed" | "interview" | "rejected" | "offer" | "declined" | "withdrawn";
export type TrackStatus = "sent" | "viewed" | "interview" | "rejected" | "offer" | "withdrawn";

export interface Application {
  id: number; job_id: number; job_title: string; company: string; job_url: string; source: string;
  score: number | null; pros: string[]; cons: string[]; status: AppStatus;
  resume_doc_id: number | null; letter_doc_id: number | null; answers: Record<string, string>; missing: string[];
  ai_answers: Record<string, { answer: string; warnings: string[] }>;
  filled: { label: string; value: string; source: string }[]; screenshots: string[]; mode: string; error: string;
  history: { at: string; status: string; note: string }[]; approved_at: string | null; submitted_at: string | null; created_at: string;
}
export interface QueueSummary { paused: boolean; daily_limit: number; sent_today: number; mode: string; auto_apply: boolean }
export interface Answer { id: number; question: string; answer: string }

export const appsApi = {
  summary: () => request<QueueSummary>("/api/applications/summary"),
  list: (view: "queue" | "tracking" | "all") => request<Application[]>(`/api/applications?view=${view}`),
  get: (id: number) => request<Application>(`/api/applications/${id}`),
  create: (job_id: number) => request<Application>("/api/applications", json("POST", { job_id })),
  approve: (id: number, answers: Record<string, string> = {}, confirmResend = false) =>
    request<Application>(`/api/applications/${id}/approve`, json("POST", { answers, remember: true, confirm_resend: confirmResend })),
  decline: (id: number) => request<Application>(`/api/applications/${id}/decline`, { method: "POST" }),
  setStatus: (id: number, status: TrackStatus, note = "") => request<Application>(`/api/applications/${id}/status`, json("POST", { status, note })),
  process: () => request<{ status: string }>("/api/applications/process", { method: "POST" }),
  screenshotUrl: (id: number, name: string) => `/api/applications/${id}/screenshots/${encodeURIComponent(name)}`,
  answers: () => request<Answer[]>("/api/answers"),
  saveAnswer: (question: string, answer: string) => request<Answer>("/api/answers", json("POST", { question, answer })),
  deleteAnswer: (id: number) => request<void>(`/api/answers/${id}`, { method: "DELETE" }),
};

export const APP_STATUS_LABEL: Record<AppStatus, string> = {
  pending: "ממתין לאישור", approved: "אושר, בתור להגשה", submitting: "מגיש...", unconfirmed: "ייתכן שנשלח", needs_input: "חסרות תשובות",
  tested: "נבדק (לא נשלח)", manual: "דורש הגשה ידנית", failed: "נכשל", sent: "נשלח", viewed: "נצפה",
  interview: "ראיון", rejected: "נדחה", offer: "הצעה", declined: "לא הוגש", withdrawn: "בוטל",
};
