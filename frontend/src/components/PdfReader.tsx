"use client";

import { ChevronDown, ChevronRight, ListTree, Minus, Plus, X } from "lucide-react";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import type { PDFDocumentProxy } from "pdfjs-dist/legacy/build/pdf.mjs";

import { clientApi } from "@/lib/client-api";

/** One entry of the book's own contents: where it starts (page, and the height on that page, in PDF units). */
type Entry = { key: string; title: string; page: number; top: number | null; level: number; items: Entry[] };

const GAP = 14; // between pages, px
const ZOOMS = [0.6, 0.75, 0.9, 1, 1.15, 1.3, 1.5, 1.75, 2];

type Dest = string | unknown[] | null;
type OutlineNode = { title: string; dest: Dest; items: OutlineNode[] };

/** The book's bookmarks, each resolved to its page and its place on that page. */
async function readOutline(doc: PDFDocumentProxy): Promise<Entry[]> {
  const raw = ((await doc.getOutline()) ?? []) as unknown as OutlineNode[];
  let n = 0;
  const walk = async (nodes: OutlineNode[], level: number): Promise<Entry[]> => {
    const out: Entry[] = [];
    for (const node of nodes) {
      let page = 0;
      let top: number | null = null;
      try {
        const dest = typeof node.dest === "string" ? await doc.getDestination(node.dest) : node.dest;
        if (Array.isArray(dest) && dest[0]) {
          page = (await doc.getPageIndex(dest[0] as Parameters<PDFDocumentProxy["getPageIndex"]>[0])) + 1;
          const kind = (dest[1] as { name?: string } | undefined)?.name;
          if (kind === "XYZ" && typeof dest[3] === "number") top = dest[3];
        }
      } catch {
        page = 0;
      }
      out.push({ key: `e${n++}`, title: node.title.trim(), page, top, level, items: await walk(node.items ?? [], level + 1) });
    }
    return out;
  };
  return walk(raw, 1);
}

/** One page: drawn when it comes near the screen, let go again when it is far away (a long book stays light). */
function PdfPage({ doc, n, width, height }: { doc: PDFDocumentProxy; n: number; width: number; height: number }) {
  const box = useRef<HTMLDivElement>(null);
  const host = useRef<HTMLDivElement>(null);
  const [near, setNear] = useState(false);

  useEffect(() => {
    const el = box.current;
    if (!el) return;
    const io = new IntersectionObserver(([e]) => setNear(e.isIntersecting), { rootMargin: "1400px 0px" });
    io.observe(el);
    return () => io.disconnect();
  }, []);

  useEffect(() => {
    const target = host.current;
    if (!target) return;
    if (!near || !width) {
      target.replaceChildren();
      return;
    }
    let cancelled = false;
    let task: { cancel: () => void; promise: Promise<unknown> } | null = null;
    (async () => {
      const page = await doc.getPage(n);
      const base = page.getViewport({ scale: 1 });
      const dpr = Math.min(window.devicePixelRatio || 1, 2);
      const vp = page.getViewport({ scale: (width / base.width) * dpr });
      const canvas = document.createElement("canvas");
      canvas.width = Math.floor(vp.width);
      canvas.height = Math.floor(vp.height);
      const ctx = canvas.getContext("2d");
      if (!ctx || cancelled) return;
      task = page.render({ canvasContext: ctx, viewport: vp });
      await task.promise;
      if (!cancelled) target.replaceChildren(canvas);
    })().catch(() => {});
    return () => {
      cancelled = true;
      task?.cancel();
    };
  }, [near, width, doc, n]);

  return (
    <div ref={box} className="pdf-page" data-page={n} style={{ width, height }}>
      <div ref={host} className="pdf-canvas" />
      <span className="pdf-page-no" aria-hidden>
        {n}
      </span>
    </div>
  );
}

/** The contents down the left: parts, their chapters (opening on a click) and the sections inside. */
function Contents({
  items,
  active,
  openKeys,
  toggle,
  go,
}: {
  items: Entry[];
  active: string;
  openKeys: Set<string>;
  toggle: (k: string) => void;
  go: (e: Entry) => void;
}) {
  return (
    <ul className="pdf-toc">
      {items.map((e) => {
        const kids = e.items.length > 0;
        const isOpen = openKeys.has(e.key);
        return (
          <li key={e.key} className={`pdf-toc-l${Math.min(e.level, 3)}`}>
            <div className={`pdf-toc-row ${active === e.key ? "is-active" : ""}`}>
              {kids && e.level > 1 ? (
                <button type="button" className="pdf-toc-fold" aria-label={isOpen ? "Close" : "Open"} aria-expanded={isOpen} onClick={() => toggle(e.key)}>
                  {isOpen ? <ChevronDown size={14} aria-hidden /> : <ChevronRight size={14} aria-hidden />}
                </button>
              ) : (
                <span className="pdf-toc-fold" aria-hidden />
              )}
              <button type="button" className="pdf-toc-link" onClick={() => go(e)} aria-current={active === e.key ? "location" : undefined}>
                <span className="pdf-toc-title">{e.title}</span>
                {e.page > 0 && <span className="pdf-toc-page">{e.page}</span>}
              </button>
            </div>
            {kids && (e.level === 1 || isOpen) && <Contents items={e.items} active={active} openKeys={openKeys} toggle={toggle} go={go} />}
          </li>
        );
      })}
    </ul>
  );
}

/**
 * A PDF book read as it is: every page in one long scroll (drawn by pdf.js as it comes into view), and down the left
 * the book's own contents - parts, chapters, sections, with their pages - to jump about; the section being read is
 * marked as you scroll. A page box and zoom above. The file comes through a short-lived signed link, like every study
 * material.
 */
export function PdfReader({ id, title }: { id: number; title: string }) {
  const [doc, setDoc] = useState<PDFDocumentProxy | null>(null);
  const [error, setError] = useState("");
  const [outline, setOutline] = useState<Entry[]>([]);
  const [base, setBase] = useState({ w: 595, h: 842 });
  const [colWidth, setColWidth] = useState(0);
  const [zoom, setZoom] = useState(1);
  // the reading line, just under the toolbar: which page it crosses, and how far down that page (PDF units)
  const [spot, setSpot] = useState({ page: 1, off: 0 });
  const [pageBox, setPageBox] = useState("1");
  const [drawer, setDrawer] = useState(false);
  const [userOpen, setUserOpen] = useState<Set<string>>(new Set());
  const [userClosed, setUserClosed] = useState<Set<string>>(new Set());
  const col = useRef<HTMLDivElement>(null);
  const pagesRef = useRef<HTMLDivElement>(null);
  const toolbar = useRef<HTMLDivElement>(null);

  // the file, then the book
  useEffect(() => {
    let cancelled = false;
    let loaded: PDFDocumentProxy | null = null;
    (async () => {
      const pdfjs = await import("pdfjs-dist/legacy/build/pdf.mjs");
      pdfjs.GlobalWorkerOptions.workerSrc = "/pdfjs/pdf.worker.min.mjs";
      const { url } = await clientApi<{ url: string }>(`/materials/${id}/link/`, { method: "POST" });
      const d = await pdfjs.getDocument({ url: `${url}?inline=1`, disableRange: true, disableStream: true }).promise;
      loaded = d;
      if (cancelled) return;
      const first = (await d.getPage(1)).getViewport({ scale: 1 });
      setBase({ w: first.width, h: first.height });
      setDoc(d);
      setOutline(await readOutline(d));
    })().catch((e: Error) => !cancelled && setError(e.message || "This book could not be opened."));
    return () => {
      cancelled = true;
      loaded?.destroy();
    };
  }, [id]);

  // the reading column's width sets the pages' width
  useEffect(() => {
    const el = col.current;
    if (!el) return;
    const ro = new ResizeObserver(([e]) => setColWidth(e.contentRect.width));
    ro.observe(el);
    return () => ro.disconnect();
  }, []);

  const width = Math.round(Math.min(colWidth, 920) * zoom);
  const height = Math.round(width * (base.h / base.w));
  const pages = doc?.numPages ?? 0;

  const goTo = useCallback(
    (page: number, top: number | null = null) => {
      if (!pages) return;
      const p = Math.min(Math.max(1, page), pages);
      const above = (toolbar.current?.getBoundingClientRect().height ?? 52) + (document.querySelector(".topbar")?.getBoundingClientRect().height ?? 60) + 8;
      const el = pagesRef.current;
      if (!el) return;
      const start = el.getBoundingClientRect().top + window.scrollY;
      const within = top == null ? 0 : Math.max(0, (base.h - top) * (width / base.w) - 8);
      window.scrollTo({ top: start + (p - 1) * (height + GAP) + within - above, behavior: "auto" });
      setDrawer(false);
    },
    [pages, base, width, height],
  );

  // which page is being read: the one across the upper third of the screen
  useEffect(() => {
    if (!pages) return;
    let frame = 0;
    const onScroll = () => {
      cancelAnimationFrame(frame);
      frame = requestAnimationFrame(() => {
        const el = pagesRef.current;
        if (!el) return;
        const top = el.getBoundingClientRect().top;
        const y = window.innerHeight * 0.33 - top;
        const p = Math.min(pages, Math.max(1, Math.floor(y / (height + GAP)) + 1));
        setPageBox(String(p));
        const line = (toolbar.current?.getBoundingClientRect().bottom ?? 0) + 24 - top;
        const sp = Math.min(pages, Math.max(1, Math.floor(line / (height + GAP)) + 1));
        const off = Math.max(0, ((line - (sp - 1) * (height + GAP)) * base.w) / Math.max(width, 1));
        setSpot((s) => (s.page === sp && Math.abs(s.off - off) < 1 ? s : { page: sp, off }));
      });
    };
    onScroll();
    addEventListener("scroll", onScroll, { passive: true });
    addEventListener("resize", onScroll);
    return () => {
      cancelAnimationFrame(frame);
      removeEventListener("scroll", onScroll);
      removeEventListener("resize", onScroll);
    };
  }, [pages, height, width, base]);

  // the contents entry being read: the last one that starts above the reading line
  const flat = useMemo(() => {
    const out: { e: Entry; path: string[] }[] = [];
    const walk = (items: Entry[], path: string[]) => items.forEach((e) => {
      out.push({ e, path });
      walk(e.items, [...path, e.key]);
    });
    walk(outline, []);
    return out;
  }, [outline]);
  const here = useMemo(() => {
    let found: { e: Entry; path: string[] } | null = null;
    for (const f of flat) {
      const { page, top } = f.e;
      if (page <= 0) continue;
      const at = top == null ? 0 : base.h - top;
      if (page < spot.page || (page === spot.page && at <= spot.off + 1)) found = f;
    }
    return found;
  }, [flat, spot, base]);
  const active = here?.e.key ?? "";
  const openKeys = useMemo(() => {
    const s = new Set(userOpen);
    for (const k of here?.path ?? []) if (!userClosed.has(k)) s.add(k);
    if (here && here.e.items.length && !userClosed.has(here.e.key)) s.add(here.e.key);
    return s;
  }, [userOpen, userClosed, here]);
  const toggle = (k: string) => {
    const open = openKeys.has(k);
    setUserOpen((s) => {
      const n = new Set(s);
      if (open) n.delete(k);
      else n.add(k);
      return n;
    });
    setUserClosed((s) => {
      const n = new Set(s);
      if (open) n.add(k);
      else n.delete(k);
      return n;
    });
  };

  const contents = outline.length ? (
    <Contents items={outline} active={active} openKeys={openKeys} toggle={toggle} go={(e) => goTo(e.page, e.top)} />
  ) : (
    <p className="muted small" style={{ padding: "8px 12px" }}>
      {doc ? "This book has no contents list." : "Opening…"}
    </p>
  );

  return (
    <div className="pdf-reader">
      <aside className="pdf-side" aria-label={`Contents of ${title}`}>
        <div className="pdf-side-title">Contents</div>
        {contents}
      </aside>

      {drawer && <div className="pdf-backdrop" aria-hidden onClick={() => setDrawer(false)} />}
      {drawer && (
        <div className="pdf-drawer" role="dialog" aria-modal="true" aria-label="Contents">
          <div className="pdf-drawer-head">
            <b>Contents</b>
            <button type="button" className="icon-btn" aria-label="Close contents" onClick={() => setDrawer(false)}>
              <X size={18} aria-hidden />
            </button>
          </div>
          {contents}
        </div>
      )}

      <div ref={col} className="pdf-main">
        <div ref={toolbar} className="pdf-toolbar">
          <button type="button" className="btn btn-ghost btn-sm pdf-contents-btn" onClick={() => setDrawer(true)}>
            <ListTree size={15} aria-hidden /> Contents
          </button>
          <b className="pdf-toolbar-title">{here?.e.title ?? title}</b>
          <form
            className="pdf-pagebox"
            onSubmit={(e) => {
              e.preventDefault();
              const n = parseInt(pageBox, 10);
              if (n) goTo(n);
            }}
          >
            <label htmlFor="pdf-page">Page</label>
            <input id="pdf-page" inputMode="numeric" value={pageBox} onChange={(e) => setPageBox(e.target.value.replace(/\D/g, ""))} aria-label="Go to page" />
            <span>/ {pages || "…"}</span>
          </form>
          <div className="pdf-zoom" role="group" aria-label="Zoom">
            <button type="button" className="icon-btn" aria-label="Smaller" disabled={zoom <= ZOOMS[0]} onClick={() => setZoom(ZOOMS[Math.max(0, ZOOMS.indexOf(zoom) - 1)])}>
              <Minus size={16} aria-hidden />
            </button>
            <button type="button" className="pdf-zoom-value" onClick={() => setZoom(1)} title="Fit to width">
              {Math.round(zoom * 100)}%
            </button>
            <button type="button" className="icon-btn" aria-label="Larger" disabled={zoom >= ZOOMS[ZOOMS.length - 1]} onClick={() => setZoom(ZOOMS[Math.min(ZOOMS.length - 1, ZOOMS.indexOf(zoom) + 1)])}>
              <Plus size={16} aria-hidden />
            </button>
          </div>
        </div>

        {error ? (
          <div className="panel" role="alert">
            {error}
          </div>
        ) : !doc ? (
          <div className="pdf-loading muted">Opening {title}…</div>
        ) : (
          <div ref={pagesRef} className="pdf-pages" style={{ gap: GAP }}>
            {Array.from({ length: pages }, (_, i) => (
              <PdfPage key={i} doc={doc} n={i + 1} width={width} height={height} />
            ))}
          </div>
        )}
      </div>
    </div>
  );
}
