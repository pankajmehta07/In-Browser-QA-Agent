export function pollSession({ load, onUpdate, onError, interval = 1500, schedule = setTimeout, unschedule = clearTimeout }) {
  const controller = new AbortController();
  let timer;
  async function poll() {
    try {
      const latest = await load(controller.signal);
      if (controller.signal.aborted) return;
      onUpdate(latest);
      if (!['queued', 'running', 'waiting_for_provider'].includes(latest.status)) return;
    } catch (error) {
      if (controller.signal.aborted) return;
      onError(error);
    }
    if (!controller.signal.aborted) timer = schedule(poll, interval);
  }
  timer = schedule(poll, interval);
  return () => { controller.abort(); unschedule(timer); };
}
