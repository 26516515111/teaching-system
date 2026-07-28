import type { Score } from "../../api/tasks";
export function ScoreSummary({ score }: { score: Score }) {
  return (
    <section aria-labelledby="score-title">
      <h3 id="score-title">评分结果</h3>
      <strong>
        {score.total_score} / {score.total_possible}
      </strong>
      <p>错误率：{Math.round(Number(score.error_rate) * 100)}%</p>
      {score.weaknesses?.length ? (
        <>
          <h4>薄弱点</h4>
          <ul>
            {score.weaknesses.map((item) => (
              <li key={item.knowledge_point}>
                <strong>{item.knowledge_point}</strong>：{item.remediation}
              </li>
            ))}
          </ul>
        </>
      ) : null}
    </section>
  );
}
