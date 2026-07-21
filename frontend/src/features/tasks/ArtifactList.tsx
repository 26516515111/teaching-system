import { Download } from "lucide-react";
import type { Artifact } from "../../api/tasks";
const labels = { markdown: "Markdown", pdf: "PDF", docx: "DOCX", pptx: "PPTX" };
export function ArtifactList({ artifacts }: { artifacts: Artifact[] }) {
  return (
    <section>
      <h3>下载产物</h3>
      <ul className="artifact-list">
        {artifacts.map((artifact) => (
          <li key={artifact.id}>
            <a
              className="icon-label"
              href={`/api/artifacts/${artifact.id}/download`}
              download
              title={`下载 ${labels[artifact.format]}`}
            >
              <Download size={16} aria-hidden="true" />
              下载 {labels[artifact.format]}
            </a>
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
