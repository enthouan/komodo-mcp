import { previewCandidate } from "./installation-preview.js";
import { PUBLISHED_RELEASE_TAG } from "./publication.js";
import { REPOSITORY_URL } from "./repository.js";

// Add a digest after receipt-based public verification on the release tracking issue.
const verifiedImages: Readonly<Record<string, { ghcr: string; dockerHub?: string; hasImageHealthcheck?: boolean }>> = {
  "v1.0.0": {
    ghcr: "sha256:edd59265ec79239312186d87da2e50c5e5795278c140b6ee4426a56f04864010",
    dockerHub: "sha256:edd59265ec79239312186d87da2e50c5e5795278c140b6ee4426a56f04864010",
  },
  "v0.9.0": {
    ghcr: "sha256:0dac5c0d80dd463c8d4eed87a8538606f2059988eb90862f8404177016ab3b21",
    hasImageHealthcheck: true,
  },
};
const publishedImage = verifiedImages[PUBLISHED_RELEASE_TAG];
if (!publishedImage) {
  throw new Error(`Missing verified GHCR digest for ${PUBLISHED_RELEASE_TAG}`);
}
if (publishedImage.dockerHub && publishedImage.dockerHub !== publishedImage.ghcr) {
  throw new Error(`Docker Hub and GHCR digests differ for ${PUBLISHED_RELEASE_TAG}`);
}
export const RELEASE_IMAGE = `ghcr.io/enthouan/komodo-mcp:${PUBLISHED_RELEASE_TAG}@${publishedImage.ghcr}`;
// Record the Hub digest for a release only after its anonymous mirror verification.
export const DOCKER_HUB_IMAGE = !previewCandidate && publishedImage.dockerHub
  ? `docker.io/enthouan/komodo-mcp:${PUBLISHED_RELEASE_TAG.slice(1)}@${publishedImage.dockerHub}`
  : undefined;
export const STDIO_RUN_ARGS = ["run", "--rm", "-i"];
if (!previewCandidate && publishedImage.hasImageHealthcheck) STDIO_RUN_ARGS.push("--no-healthcheck");
export const INSTALL_IMAGE = previewCandidate
  ? `komodo-mcp-candidate@${previewCandidate.indexDigest}`
  : RELEASE_IMAGE;
export const INSTALL_COMPOSE_URL = `https://raw.githubusercontent.com/enthouan/komodo-mcp/${previewCandidate?.revision ?? PUBLISHED_RELEASE_TAG}/compose.yaml`;
export function installationSourceUrl(tag: string) {
  if (tag === "v0.8.0" || tag === "v0.9.0") {
    return `${REPOSITORY_URL}/releases/download/${tag}/komodo-mcp-${tag}-source.tar.gz`;
  }
  return `${REPOSITORY_URL}/tree/${tag}`;
}
export const INSTALLATION_SOURCE_URL = installationSourceUrl(PUBLISHED_RELEASE_TAG);
