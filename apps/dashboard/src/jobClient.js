import { apiRequest, jsonRequest } from "./api.js";

export async function runJob(kind, input, onProgress = () => {}) {
  let job = await apiRequest("/jobs", jsonRequest("POST", { kind, input, requestKey: crypto.randomUUID() }));
  onProgress(job);
  while (["queued", "running"].includes(job.status)) {
    await new Promise(resolve => setTimeout(resolve, 1000));
    job = await apiRequest(`/jobs/${job.id}`);
    onProgress(job);
  }
  if (job.status !== "completed") throw new Error(job.errorMessage || `Job ${job.status}.`);
  return job.result;
}
