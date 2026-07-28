import { Download } from "lucide-react";
import { useState } from "react";
import type { Artifact } from "../../api/tasks";
import { downloadAndShareArtifact } from "../../platform/download";
import { apiUrl, isAndroidApp } from "../../platform/mobile";
const labels = { markdown: "Markdown", pdf: "PDF", docx: "DOCX", pptx: "PPTX" };
export function ArtifactList({ artifacts }: { artifacts: Artifact[] }) {
  const [downloadingId, setDownloadingId] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  async function download(artifact: Artifact) {
    setDownloadingId(artifact.id);
    setError(null);
    try {
      await downloadAndShareArtifact(artifact);
    } catch {
      setError("下载失败，请稍后重试。");
    } finally {
      setDownloadingId(null);
    }
  }

  return (
    <section>
      <h3>下载产物</h3>
      {error && <p role="alert">{error}</p>}
      <ul className="artifact-list">
        {artifacts.map((artifact) => (
          <li key={artifact.id}>
            {isAndroidApp ? (
              <button
                className="icon-label"
                type="button"
                title={`下载 ${labels[artifact.format]}`}
                disabled={downloadingId !== null}
                onClick={() => void download(artifact)}
              >
                <Download size={16} aria-hidden="true" />
                {downloadingId === artifact.id ? "正在下载" : "打开或分享"}{" "}
                {labels[artifact.format]}
              </button>
            ) : (
              <a
                className="icon-label"
                href={apiUrl(`/artifacts/${artifact.id}/download`)}
                download
                title={`下载 ${labels[artifact.format]}`}
              >
                <Download size={16} aria-hidden="true" />
                下载 {labels[artifact.format]}
              </a>
            )}
            <small>{formatSize(artifact.size_bytes)}</small>
          </li>
        ))}
      </ul>
    </section>
  );
}
function formatSize(bytes: number) {
  return bytes < 1024
    ? `${bytes} B`
    : `${(bytes / 1024).toFixed(bytes % 1024 ? 1 : 0)} KB`;
}
