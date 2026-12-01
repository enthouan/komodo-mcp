import { previewCandidate } from "./installation-preview.js";
import { PUBLISHED_RELEASE_TAG } from "./publication.js";
import { REPOSITORY_URL } from "./repository.js";

// Add a digest after receipt-based public verification on the release tracking issue.
const verifiedImageDigests: Readonly<Record<string, string>> = {
  "v0.9.0": "sha256:0dac5c0d80dd463c8d4eed87a8538606f2059988eb90862f8404177016ab3b21",
};
const imageDigest = verifiedImageDigests[PUBLISHED_RELEASE_TAG];
if (!imageDigest) {
  throw new Error(`Missing verified GHCR digest for ${PUBLISHED_RELEASE_TAG}`);
}
export const RELEASE_IMAGE = `ghcr.io/enthouan/komodo-mcp:${PUBLISHED_RELEASE_TAG}@${imageDigest}`;
export const INSTALL_IMAGE = previewCandidate
  ? `komodo-mcp-candidate@${previewCandidate.indexDigest}`
  : RELEASE_IMAGE;
export const INSTALL_COMPOSE_URL = `https://raw.githubusercontent.com/enthouan/komodo-mcp/${previewCandidate?.revision ?? PUBLISHED_RELEASE_TAG}/compose.yaml`;
export const INSTALLATION_SOURCE_URL = `${REPOSITORY_URL}/releases/download/${PUBLISHED_RELEASE_TAG}/komodo-mcp-${PUBLISHED_RELEASE_TAG}-source.tar.gz`;
