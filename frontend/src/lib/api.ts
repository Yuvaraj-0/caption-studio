import type { JobRecord, Project } from "@shared/types";
export async function api<T>(path: string, body?: unknown, method = body ? "POST" : "GET"): Promise<T> {
  const res = await fetch("/api/" + path, {
    method,
    cache: "no-store",
    ...(body ? { headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) } : {}),
  });
  const value = await res.json();
  if (!res.ok) throw Error(value.detail ?? "Request failed");
  return value;
}
export async function uploadMedia(file: File): Promise<{ path: string }> {
  const form = new FormData();
  form.append("file", file);
  const base = process.env.NEXT_PUBLIC_BACKEND_URL ?? "http://127.0.0.1:8000";
  const r = await fetch(base + "/api/media/upload", { method: "POST", body: form });
  if (!r.ok) throw Error("Upload failed. Check your file and local API.");
  return r.json();
}
export async function watch(job: JobRecord, set: (job: JobRecord) => void) {
  for (;;) {
    set(job);
    if (job.status === "done") return job;
    if (["failed", "cancelled"].includes(job.status)) throw Error(job.error || job.message);
    await new Promise((r) => setTimeout(r, 450));
    job = await api<JobRecord>("jobs/" + job.id);
  }
}
export const getProject = (id: string) => api<Project>("projects/" + id);
