import type { ContentVersion } from "../../api/tasks";
export function VersionPreview({ version }: { version: ContentVersion }) {
  const content = version.content;
  const sections =
    content.audience === "student" ? content.sections : content.lesson.sections;
  return (
    <div data-testid="version-preview" className="version-preview">
      <small>版本 {version.version_number}</small>
      <h2>{content.title}</h2>
      {sections.map((section) => (
        <section key={section.heading}>
          <h3>{section.heading}</h3>
          <p>{section.body}</p>
        </section>
      ))}
      {content.audience === "teacher" && (
        <section aria-labelledby="citations-title">
          <h3 id="citations-title">引用</h3>
          <ul>
            {content.citations.map((citation) => (
              <li key={citation.id}>
                {citation.source} · {citation.locator}
              </li>
            ))}
          </ul>
        </section>
      )}
    </div>
  );
}
