/**
 * Picture — a stored picture address drawn under the same rule as a picture in
 * a page's text (#1138, D297): an `<img>` only when it is one this app stores
 * (`ownPicture.js`); an outside address is a link to it, so opening the page
 * makes no request to that server; anything else draws nothing.
 */

import { isOwnPicture, outsidePictureHref } from "./ownPicture.js";

export function Picture({ src, alt = "", className }) {
  if (isOwnPicture(src)) return <img className={className} src={src} alt={alt} />;
  const href = outsidePictureHref(src);
  if (!href) return null;
  return (
    <a className="wtx-link wtx-link--web" href={href} target="_blank" rel="noopener noreferrer">
      {alt || src}
    </a>
  );
}
