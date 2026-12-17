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

async function request<T>(path: string, init?: RequestInit): Promise<T> {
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
