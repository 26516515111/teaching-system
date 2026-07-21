import { useEffect } from "react";
import { useQueryClient } from "@tanstack/react-query";
import type { Task, TaskStatus } from "../../api/tasks";

const statuses: TaskStatus[] = [
  "draft",
  "queued",
  "running",
  "waiting_answer",
  "waiting_approval",
  "completed",
  "failed",
  "needs_attention",
];
const eventNames = [
  "status",
  "running",
  "waiting_answer",
  "waiting_approval",
  "completed",
  "failed",
  "needs_attention",
];
export function useTaskEvents(taskId: string, enabled = true) {
  const client = useQueryClient();
  useEffect(() => {
    if (!enabled || !taskId || typeof EventSource === "undefined") return;
    // Same-origin cookies are sent by EventSource; reconnects carry Last-Event-ID.
    const source = new EventSource(`/api/tasks/${taskId}/events`);
    const update = (event: Event) => {
      if (!(event instanceof MessageEvent) || typeof event.data !== "string")
        return;
      try {
        const payload: unknown = JSON.parse(event.data);
        if (!payload || typeof payload !== "object") return;
        const status = (payload as { status?: unknown }).status;
        if (
          typeof status !== "string" ||
          !statuses.includes(status as TaskStatus)
        )
          return;
        client.setQueryData<Task>(["tasks", taskId], (old) =>
          old
            ? {
                ...old,
                status: status as TaskStatus,
                error:
                  typeof (payload as { error?: unknown }).error === "string"
                    ? (payload as { error: string }).error
                    : old.error,
              }
            : old,
        );
        if (status === "waiting_approval")
          void client.invalidateQueries({
            queryKey: ["tasks", taskId, "approval"],
          });
        // waiting_answer/completed/failed/needs_attention change the read
        // model (exercises, artifacts, score, version) that the optimistic
        // status patch does not carry, so refetch the full task detail.
        if (
          status === "waiting_answer" ||
          status === "completed" ||
          status === "failed" ||
          status === "needs_attention"
        )
          void client.invalidateQueries({ queryKey: ["tasks", taskId] });
      } catch {
        /* Ignore malformed server events. */
      }
    };
    eventNames.forEach((name) => source.addEventListener(name, update));
    return () => source.close();
  }, [client, enabled, taskId]);
}
