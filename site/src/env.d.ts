/// <reference types="vite/client" />

interface ImportMetaEnv {
  /** The builder API's URL; empty when the server that serves the site is the builder. */
  readonly VITE_API_URL?: string;
  /** The project's source repository, linked from the header. */
  readonly VITE_REPO_URL?: string;
  /** The Docker image on Docker Hub, linked when this copy of the site has no builder. */
  readonly VITE_DOCKER_IMAGE?: string;
}
