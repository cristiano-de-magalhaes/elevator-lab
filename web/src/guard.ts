/** Pages with unsaved changes register `isDirty`; leaving the page asks for confirmation. */
let check: (() => boolean) | null = null;

export function setDirtyCheck(fn: (() => boolean) | null) {
  check = fn;
}

export function isDirty(): boolean {
  return check?.() ?? false;
}
