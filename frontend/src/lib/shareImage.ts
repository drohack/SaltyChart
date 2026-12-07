/**
 * The half of "Share as image" that does not depend on what is shared: load
 * dom-to-image-more, render a prepared node to a JPEG, and open it in a new
 * tab. Each caller builds its own off-screen clone first - that DOM work is
 * per-surface and brittle, and stays with the surface.
 */

export interface Shot {
  bg: string;
  width: number;
  height: number;
}

export interface ExportJpegOpts {
  /** The new tab's `<title>` and the image's `alt`. */
  title: string;
  alt: string;
  /**
   * Disable the cross-origin Google Fonts sheets while rendering:
   * dom-to-image enumerates every sheet's `cssRules`, and a cross-origin one
   * throws a SecurityError. They are re-enabled however the render ends.
   */
  skipFontSheets?: boolean;
  /**
   * Runs once the library has loaded (and after the font sheets are off), just
   * before the render, and returns the capture's background and size - so a
   * caller measures the node as it will actually be drawn.
   */
  prepare: () => Shot | Promise<Shot>;
}

/** Throws whatever the render throws; the caller owns the clone and its cleanup. */
export async function exportJpeg(node: HTMLElement, { title, alt, skipFontSheets = false, prepare }: ExportJpegOpts): Promise<void> {
  const disabledSheets: CSSStyleSheet[] = [];
  try {
    // Lazy-loaded so it only ships in a chunk when someone clicks Share.
    const mod = await import('dom-to-image-more');
    const toJpeg = (mod.toJpeg ?? mod.default?.toJpeg) as (
      node: HTMLElement,
      opts: any
    ) => Promise<string>;

    if (skipFontSheets) {
      Array.from(document.styleSheets).forEach((ss) => {
        const href = (ss as CSSStyleSheet).href;
        if (href && href.startsWith('https://fonts.googleapis.com')) {
          disabledSheets.push(ss as CSSStyleSheet);
          (ss as any).disabled = true;
        }
      });
    }

    const { bg, width, height } = await prepare();
    const dataUrl = await toJpeg(node, {
      bgcolor: bg,
      quality: 0.95,
      cacheBust: true,
      pixelRatio: 2,
      width,
      height
    });

    const w = window.open();
    if (w) {
      w.document.open();
      w.document.write(`<!DOCTYPE html><html><head><meta charset="utf-8" /><title>${title}</title><style>html,body{margin:0;padding:0;display:flex;justify-content:center;align-items:center;height:100vh;background:#fff} img{max-width:100vw;max-height:100vh;width:auto;height:auto}</style></head><body><img src="${dataUrl}" alt="${alt}" /></body></html>`);
      w.document.close();
    }
  } finally {
    disabledSheets.forEach((ss) => ((ss as any).disabled = false));
  }
}
