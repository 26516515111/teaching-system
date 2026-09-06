import { ApiProblem } from "../api";

export function Loading({ children = "正在载入…" }: { children?: string }) {
  return <p className="loading" role="status">{children}</p>;
}

export function Problem({ error }: { error: unknown }) {
  if (!error) return null;
  const raw = error instanceof ApiProblem ? error.detail ?? error.code ?? error.title : error instanceof Error ? error.message : "请求失败，请稍后重试。";
  const messages: Record<string, string> = {
    chat_provider_error: "内容服务暂时没有响应。请稍后重试，课程资料和任务输入已为你保留。",
    chat_provider_unavailable: "内容服务暂时不可用。请稍后重试。",
    chat_timeout: "内容生成超时了。请稍后重试，或减少一次生成的资料范围。",
    generated_content_invalid: "内容已生成，但格式校验未通过。请重新生成一次。",
  };
  const message = messages[raw] ?? (
    raw.includes("messages[") && raw.includes("role")
      ? "内容服务请求格式已自动修复，请重新从 checkpoint 重试。"
      : raw.startsWith("chat_provider_error:")
        ? "内容服务拒绝了这次请求。请缩小资料范围后重试。"
        : raw
  );
  return <p className="problem" role="alert">{message}</p>;
}

export function Empty({ title, detail, action }: { title: string; detail: string; action?: React.ReactNode }) {
  return <div className="empty"><strong>{title}</strong><p>{detail}</p>{action}</div>;
}
