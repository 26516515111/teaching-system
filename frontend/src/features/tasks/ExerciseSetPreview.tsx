import type { Exercise } from "../../api/tasks";

export function ExerciseSetPreview({ exercises }: { exercises: Exercise[] }) {
  return (
    <section aria-labelledby="generated-exercises-title">
      <h3 id="generated-exercises-title">生成题目</h3>
      <ol className="exercise-result-list">
        {exercises.map((exercise) => (
          <li key={exercise.id}>
            <strong>{exercise.prompt}</strong>
            <p>
              {exercise.exercise_type === "objective" ? "客观题" : "主观题"}
              {" · "}
              {exercise.knowledge_point}
              {" · "}
              {exercise.max_score} 分
            </p>
            {exercise.options?.length ? (
              <ul>
                {exercise.options.map((option) => (
                  <li key={option}>{option}</li>
                ))}
              </ul>
            ) : null}
          </li>
        ))}
      </ol>
    </section>
  );
}
