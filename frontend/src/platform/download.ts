import { Directory, Filesystem } from "@capacitor/filesystem";
import { Share } from "@capacitor/share";

import { ApiProblem } from "../api/client";
import type { Artifact } from "../api/tasks";
import { apiUrl, getAccessToken } from "./mobile";

export async function downloadAndShareArtifact(
  artifact: Artifact,
): Promise<void> {
  const token = await getAccessToken();
  const response = await fetch(apiUrl(`/artifacts/${artifact.id}/download`), {
    headers: token ? { Authorization: `Bearer ${token}` } : {},
  });
  if (!response.ok) throw await ApiProblem.fromResponse(response);

  const data = await blobToBase64(await response.blob());
  const filename = `artifact-${artifact.id}.${artifact.format}`;
  const result = await Filesystem.writeFile({
    path: filename,
    data,
    directory: Directory.Cache,
  });
  await Share.share({
    title: filename,
    dialogTitle: "打开或分享学习产物",
    url: result.uri,
  });
}

function blobToBase64(blob: Blob): Promise<string> {
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onerror = () =>
      reject(reader.error ?? new Error("读取下载文件失败"));
    reader.onload = () => {
      const result = reader.result;
      if (typeof result !== "string") {
        reject(new Error("读取下载文件失败"));
        return;
      }
      resolve(result.slice(result.indexOf(",") + 1));
    };
    reader.readAsDataURL(blob);
  });
}
