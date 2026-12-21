// The isotipo of Agatha OS: a schnauzer with a halo, its brows and nose bridge
// forming the "A". Extracted from the vector brandbook (docs/brand/README.md);
// drawn in currentColor so the theme picks its ink.

import isotipo from "./isotipo.svg?url";

// The path lives in isotipo.svg, an asset the browser caches apart from the
// app's script; `<use>` draws it in the ink of the text around it.
const ISOTIPO = `${isotipo}#isotipo`;

export function Isotipo(props: { className?: string; title?: string }) {
  return (
    <svg
      className={props.className}
      viewBox="0 0 88 90"
      role={props.title === undefined ? undefined : "img"}
      aria-hidden={props.title === undefined ? true : undefined}
      aria-label={props.title}
      focusable="false"
    >
      <use href={ISOTIPO} />
    </svg>
  );
}
