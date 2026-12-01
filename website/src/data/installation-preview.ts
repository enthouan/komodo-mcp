/** The documentation review deploy can install the exact packaged main candidate before a release exists. */
export const REVIEW_CANDIDATE = {
  revision: "097ae18954992724f541f9e9e250a1e9136c06b1",
  version: "0.9.0",
  nativeRun: "45898798181",
  containerRun: "45898798198",
  archiveSha256: "216533a21f2a09f3c51c6129ba11a94f2b0265dc89ae884608cad47b5a0bf3cb",
  indexDigest: "sha256:b293b2bcdd4118115989a7438d6232de816aed19cdb7b01e1712e48003f2e565",
};

export function installationCandidate(env: Readonly<Record<string, string | undefined>>) {
  return env.CF_PAGES === "1" && env.CF_PAGES_BRANCH === "antoine/stable-operator-docs"
    ? REVIEW_CANDIDATE
    : undefined;
}

export const previewCandidate = installationCandidate(process.env);
