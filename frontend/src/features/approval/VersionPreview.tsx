import type { ContentVersion, RoleContent } from "../../api/tasks";
export function VersionPreview({ version }: { version: ContentVersion }) {
  return (
    <ContentPreview
      content={version.content}
      label={`版本 ${version.version_number}`}
    />
  );
}

export function ContentPreview({
  content,
  label,
  showSlides = true,
}: {
  content: RoleContent;
  label: string;
  /** 草稿预览隐藏 PPT；审批/最终版本默认展示完整内容。 */
  showSlides?: boolean;
}) {
  const sections =
    content.audience === "student" ? content.sections : content.lesson.sections;
  return (
    <div data-testid="version-preview" className="version-preview">
      <small>{label}</small>
      <h2>{content.title}</h2>
      {content.audience === "teacher" && (
        <section>
          <h3>课程目标</h3>
          <ul>
            {content.objectives.map((objective) => (
              <li key={objective}>{objective}</li>
            ))}
          </ul>
        </section>
      )}
      {sections.map((section) => (
        <section key={section.heading}>
          <h3>{section.heading}</h3>
          <p>{section.body}</p>
        </section>
      ))}
      {content.audience === "teacher" && (
        <>
          {showSlides && (
            <section>
              <h3>幻灯片</h3>
              {content.slides.map((slide, index) => (
                <article
                  className="slide-preview"
                  key={`${slide.title}-${index}`}
                >
                  <h4>{slide.title}</h4>
                  <small>对应章节：{slide.lesson_section}</small>
                  <ul>
                    {slide.bullets.map((bullet) => (
                      <li key={bullet}>{bullet}</li>
                    ))}
                  </ul>
                  <p>讲者备注：{slide.speaker_notes}</p>
                </article>
              ))}
            </section>
          )}
        </>
      )}
      <SourceCitations content={content} />
    </div>
  );
}

function SourceCitations({ content }: { content: RoleContent }) {
  const citations = content.audience === "teacher" ? content.citations : [];
  return (
    <section aria-labelledby="citations-title">
      <h3 id="citations-title">引用与来源</h3>
      {citations.length > 0 ? (
        <ul>
          {citations.map((citation) => (
            <li key={citation.id}>
              {citation.source} · {citation.locator}
            </li>
          ))}
        </ul>
      ) : (
        <p className="muted">未提供引用来源。</p>
      )}
    </section>
  );
}
