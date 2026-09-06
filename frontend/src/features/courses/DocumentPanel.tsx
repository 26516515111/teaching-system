import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Trash2, Upload } from "lucide-react";
import type { ChangeEvent } from "react";

import {
  deleteDocument,
  listDocuments,
  uploadDocument,
  type CourseDocument,
  type DocumentState,
} from "../../api/courses";
import { Problem } from "../auth/LoginPage";

export function DocumentPanel({
  courseId,
  canManage,
}: {
  courseId: string;
  canManage: boolean;
}) {
  const client = useQueryClient();
  const queryKey = ["courses", courseId, "documents"];
  const documents = useQuery({
    queryKey,
    queryFn: () => listDocuments(courseId),
    refetchInterval: (query) =>
      query.state.data?.some(
        (document) =>
          document.state === "pending" || document.state === "processing",
      )
        ? 1_000
        : false,
  });
  const upload = useMutation({
    mutationFn: (file: File) => uploadDocument(courseId, file),
    onSuccess: (document) => {
      client.setQueryData<CourseDocument[]>(queryKey, (current = []) => [
        ...current.filter((item) => item.id !== document.id),
        document,
      ]);
    },
  });
  const remove = useMutation({
    mutationFn: (documentId: string) => deleteDocument(courseId, documentId),
    onSuccess: () => client.invalidateQueries({ queryKey }),
  });

  function chooseFile(event: ChangeEvent<HTMLInputElement>) {
    const file = event.target.files?.[0];
    if (file) upload.mutate(file);
    event.target.value = "";
  }

  return (
    <section aria-labelledby="documents-title" className="document-panel">
      <div className="document-heading">
        <h2 id="documents-title">课程资料</h2>
        {canManage && (
          <label className="document-upload">
            <span className="icon-label" title="上传课程资料">
              <Upload size={16} aria-hidden="true" />
              {upload.isPending ? "正在解析并入库" : "上传课程资料"}
            </span>{" "}
            <input
              className="document-file-input"
              type="file"
              aria-label="上传课程资料"
              accept=".pdf,.docx,.pptx,.txt,.md"
              onChange={chooseFile}
              disabled={upload.isPending}
            />
          </label>
        )}
      </div>
      <Problem error={documents.error ?? upload.error ?? remove.error} />
      {documents.isPending && <p role="status">正在载入资料…</p>}
      {documents.data?.length === 0 && <p>暂无课程资料。</p>}
      <ul className="document-list">
        {documents.data?.map((document) => (
          <li key={document.id} className="document-row">
            <div className="document-file">
              <span className="document-filename">
                {document.original_filename}
              </span>
              {document.state !== "ready" && (
                <div
                  className={`progress-track progress-track-sm doc-progress-${document.state}`}
                  role="progressbar"
                  aria-label={`解析进度：${stateLabel[document.state]}`}
                  aria-valuemin={0}
                  aria-valuemax={100}
                  aria-valuenow={stateProgress[document.state]}
                >
                  <div
                    className="progress-fill"
                    style={{
                      transform: `scaleX(${stateProgress[document.state] / 100})`,
                    }}
                  />
                  {document.state === "processing" && (
                    <div className="progress-shimmer" />
                  )}
                </div>
              )}
            </div>
            <span className={`doc-status doc-status-${document.state}`}>
              {stateLabel[document.state]}
            </span>
            {canManage && (
              <button
                className="icon-label"
                type="button"
                aria-label={`删除 ${document.original_filename}`}
                title={`删除 ${document.original_filename}`}
                onClick={() => remove.mutate(document.id)}
                disabled={remove.isPending}
              >
                <Trash2 size={16} aria-hidden="true" />
                删除
              </button>
            )}
          </li>
        ))}
      </ul>
    </section>
  );
}

const stateLabel: Record<DocumentState, string> = {
  pending: "等待处理",
  processing: "处理中",
  ready: "已就绪",
  failed: "处理失败",
};

const stateProgress: Record<DocumentState, number> = {
  pending: 30,
  processing: 70,
  ready: 100,
  failed: 100,
};
