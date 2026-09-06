import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import {
  deleteMemoryProfile,
  getMemoryProfile,
  updateMemoryProfile,
} from "../../api/tasks";
import { ProfileLabelEditor, type ProfileLabelView } from "./ProfileLabelEditor";

export function ProfileMemoryPage() {
  const client = useQueryClient();
  const profile = useQuery({ queryKey: ["memory", "profile"], queryFn: getMemoryProfile });
  const save = useMutation({
    mutationFn: ({ semanticKey, edit }: { semanticKey: string; edit: { value: string; enabled: boolean; pinned: boolean } }) => updateMemoryProfile(semanticKey, edit),
    onSuccess: () => client.invalidateQueries({ queryKey: ["memory", "profile"] }),
  });
  const remove = useMutation({
    mutationFn: (semanticKey: string) => deleteMemoryProfile(semanticKey),
    onSuccess: () => client.invalidateQueries({ queryKey: ["memory", "profile"] }),
  });
  if (profile.isPending) return <p role="status">正在载入偏好记忆…</p>;
  if (profile.error) return <p role="alert">无法载入偏好记忆。</p>;
  const labels = profile.data?.labels ?? [];
  return (
    <section>
      <h1>偏好记忆</h1>
      {labels.length === 0 ? <p>暂无偏好记录。</p> : labels.map((label) => (
        <ProfileLabelEditor
          key={label.semantic_key}
          label={label as ProfileLabelView}
          onSave={(edit) => save.mutate({ semanticKey: label.semantic_key, edit })}
          onDelete={() => remove.mutate(label.semantic_key)}
        />
      ))}
    </section>
  );
}
