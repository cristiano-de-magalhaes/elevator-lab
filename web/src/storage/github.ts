// Publishing to the GitHub repository. A bundle goes into inbox/; the library workflow checks it,
// turns it into files under shared/, runs official benchmarks for new algorithms and redeploys.
// Two ways in: the contents API with the person's own token, or uploading the file on github.com.

function detectRepo(): string | null {
  const host = location.hostname;
  if (!host.endsWith(".github.io")) return null;
  const owner = host.split(".")[0];
  const repo = location.pathname.split("/").filter(Boolean)[0];
  return repo ? `${owner}/${repo}` : null;
}

/** "owner/name": from the build (GITHUB_REPOSITORY in Actions), else the Pages address, else the default. */
export const REPO: string = (import.meta.env.VITE_REPO as string | undefined) || detectRepo() || "cristiano-de-magalhaes/elevator-lab";
export const REPO_URL = `https://github.com/${REPO}`;
export const BRANCH = "main";
export const INBOX_UPLOAD_URL = `${REPO_URL}/upload/${BRANCH}/inbox`;
export const LIBRARY_RUNS_URL = `${REPO_URL}/actions/workflows/library.yml`;
export const TOKEN_URL = "https://github.com/settings/personal-access-tokens/new";

const TOKEN_KEY = "elevlab.github_token";

export function savedToken(): string {
  try {
    return sessionStorage.getItem(TOKEN_KEY) ?? localStorage.getItem(TOKEN_KEY) ?? "";
  } catch {
    return "";
  }
}

/** Kept for this tab only, or on this device when `remember` is set. Never sent anywhere but api.github.com. */
export function keepToken(token: string, remember: boolean) {
  try {
    sessionStorage.removeItem(TOKEN_KEY);
    localStorage.removeItem(TOKEN_KEY);
    if (token) (remember ? localStorage : sessionStorage).setItem(TOKEN_KEY, token);
  } catch {
    /* storage blocked: the token is just not remembered */
  }
}

export function tokenRemembered(): boolean {
  try {
    return !!localStorage.getItem(TOKEN_KEY);
  } catch {
    return false;
  }
}

function base64Utf8(text: string): string {
  const bytes = new TextEncoder().encode(text);
  let bin = "";
  for (let i = 0; i < bytes.length; i += 0x8000) bin += String.fromCharCode(...bytes.subarray(i, i + 0x8000));
  return btoa(bin);
}

export interface Published { path: string; fileUrl: string; commitUrl: string }

export async function publishBundle(token: string, filename: string, text: string): Promise<Published> {
  const path = `inbox/${filename}`;
  let res: Response;
  try {
    res = await fetch(`https://api.github.com/repos/${REPO}/contents/${path}`, {
      method: "PUT",
      headers: { Authorization: `Bearer ${token}`, Accept: "application/vnd.github+json", "X-GitHub-Api-Version": "2022-11-28" },
      body: JSON.stringify({ message: `Publish ${filename} from Elevator Lab`, content: base64Utf8(text), branch: BRANCH }),
    });
  } catch {
    throw new Error("Couldn't reach GitHub. Check your connection, or use the upload option instead.");
  }
  if (!res.ok) {
    const why = await res.json().then((j) => j?.message ?? "", () => "");
    if (res.status === 401) throw new Error("GitHub didn't accept this token (expired or mistyped?).");
    if (res.status === 403 || res.status === 404)
      throw new Error(`This token can't write to ${REPO}. It needs access to this repository with “Contents: Read and write”. ` +
        "Without write access, use the upload option (GitHub then offers a pull request).");
    throw new Error(`GitHub refused the upload (${res.status}${why ? `: ${why}` : ""}).`);
  }
  const j = await res.json();
  return { path, fileUrl: j?.content?.html_url ?? `${REPO_URL}/blob/${BRANCH}/${path}`, commitUrl: j?.commit?.html_url ?? REPO_URL };
}
