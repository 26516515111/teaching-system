# Optional local build assets

The backend image downloads the pinned Noto Sans CJK SC font
(`font-ttf-noto-cjk-2.004-h77eed37_0`) during `docker compose build` and verifies
its SHA-256. When the network blocks that download, place the extracted
`NotoSansCJKsc-VF.ttf` in this directory before building; the Dockerfile prefers
this local copy and still verifies the same SHA-256, so the artifact is identical
either way. Binary assets here are git-ignored and never committed.
