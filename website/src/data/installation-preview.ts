/** The documentation review deploy can install the exact packaged main candidate before a release exists. */
export const REVIEW_CANDIDATE = {
  revision: "96424627b23c5129867ba9b64f1a71213fa7aa14",
  version: "0.9.0",
  nativeRun: "46813861230",
  containerRun: "46813861269",
  archiveSha256: "377069b58c758240085de232fbdd77f617f5794aecaf107fc157c75bec8a7928",
  sourceSha256: "ea91bef2ad9d3d7bd127d24377b4bf17de54353094c2ddc5d95cbd14775248c9",
  indexDigest: "sha256:00d36f199cf3008027a214e88da4a2b6424d6850f710e78881daa52091b32eea",
};

export function installationCandidate(env: Readonly<Record<string, string | undefined>>) {
  return env.CF_PAGES === "1" && env.CF_PAGES_BRANCH === "antoine/stable-operator-docs"
    ? REVIEW_CANDIDATE
    : undefined;
}

export const previewCandidate = installationCandidate(process.env);
