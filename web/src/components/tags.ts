import { h } from "../dom";
import { Item, sourceOf } from "../storage/repo";

const TITLES = {
  mine: "Saved in this browser only",
  shared: "Published to the repository by someone",
  official: "Official benchmark, run by GitHub Actions with CPython",
  library: "Shipped with the project",
};

/** The little source tag next to an item: mine / shared / official / library. */
export function sourceTag(it: Item | "mine" | "shared" | "official" | "library") {
  const src = typeof it === "string" ? it : sourceOf(it);
  return h("span", { class: `tag ${src}`, title: TITLES[src] }, src);
}
