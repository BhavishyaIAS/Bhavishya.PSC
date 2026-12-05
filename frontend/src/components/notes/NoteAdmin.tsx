"use client";

import { FileUp, Pencil, Save, Trash2, X } from "lucide-react";
import { useRouter } from "next/navigation";
import { useEffect, useRef, useState } from "react";

import { RichEditor } from "@/components/rich/RichEditor";
import { ConfirmDialog, Modal } from "@/components/ui/Modal";
import { StatusBadge } from "@/components/ui/bits";
import { useToast } from "@/components/ui/Toast";
import { clientApi } from "@/lib/client-api";
import type { NoteKind, RichDoc, Status } from "@/lib/types";

/*
 * The admin's own tools on the notes pages, for each module (Detailed, Prelims, Mains) on its own: every sub-topic
 * has Upload (a Word file), Edit and Save; every chapter has Upload for a Word file of all its sub-topics. An upload is
 * never saved straight away: it opens in the editor (or, for a chapter, a list of what goes where) to check, then
 * Save. Students never see any of this - the pages render it for admins only, and the server refuses everyone else.
 */

const EMPTY: RichDoc = { type: "doc", content: [] };
const WORD = ".docx,application/vnd.openxmlformats-officedocument.wordprocessingml.document";

/** Where a sub-topic's upload waits while its page opens in the editor. */
const stashKey = (mtId: number, kind: NoteKind) => `note-upload:${kind}:${mtId}`;

async function convert(file: File, target: { micro_theme: number } | { topic: number }) {
  const form = new FormData();
  form.set("file", file);
  for (const [k, v] of Object.entries(target)) form.set(k, String(v));
  return clientApi<unknown>("/manage/docx-note/", { method: "POST", body: form });
}

function saveNote(mtId: number, kind: NoteKind, body: RichDoc, status: Status) {
  return clientApi(`/manage/micro-themes/${mtId}/notes/${kind}/`, { method: "PUT", json: { body, status } });
}

/** A hidden file box behind a button. */
function useFilePicker(onFile: (f: File) => void) {
  const input = useRef<HTMLInputElement>(null);
  const el = (
    <input
      ref={input}
      type="file"
      accept={WORD}
      hidden
      onChange={(e) => {
        const f = e.target.files?.[0];
        e.target.value = "";
        if (f) onFile(f);
      }}
    />
  );
  return { open: () => input.current?.click(), el };
}

/**
 * One sub-topic's notes on its page, for an admin: read as students do, with Upload and Edit above; Edit (or an
 * upload) turns the notes into the editor in place, with Save, Cancel and whether students see it.
 */
export function TopicNoteEditor({
  mtId,
  kind,
  kindLabel,
  title,
  note,
  startEditing,
  fullEditorHref,
  children,
}: {
  mtId: number;
  kind: NoteKind;
  kindLabel: string;
  title: string;
  note: { body: RichDoc; status: Status } | null;
  startEditing: boolean;
  fullEditorHref: string;
  children: React.ReactNode;
}) {
  const toast = useToast();
  const router = useRouter();
  const [editing, setEditing] = useState(false);
  const [body, setBody] = useState<RichDoc>(note?.body ?? EMPTY);
  const [status, setStatus] = useState<Status>(note?.status ?? "published");
  const [dirty, setDirty] = useState(false);
  const [from, setFrom] = useState(""); // the file an upload came from
  const [version, setVersion] = useState(0); // a new value for the editor
  const [busy, setBusy] = useState(false);
  const [confirmDelete, setConfirmDelete] = useState(false);

  const begin = (doc: RichDoc, file = "") => {
    setBody(doc);
    setFrom(file);
    setDirty(!!file);
    setStatus(note?.status ?? "published");
    setVersion((v) => v + 1);
    setEditing(true);
  };

  // opened with ?edit=1: straight into the editor, with a file uploaded from the topic list if one is waiting
  useEffect(() => {
    if (!startEditing) return;
    let waiting: { doc: RichDoc; file: string } | null = null;
    try {
      const raw = sessionStorage.getItem(stashKey(mtId, kind));
      sessionStorage.removeItem(stashKey(mtId, kind));
      waiting = raw ? JSON.parse(raw) : null;
    } catch {}
    // eslint-disable-next-line react-hooks/set-state-in-effect -- once, on opening
    begin(waiting?.doc ?? note?.body ?? EMPTY, waiting?.file ?? "");
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  useEffect(() => {
    if (!dirty) return;
    const warn = (e: BeforeUnloadEvent) => e.preventDefault();
    addEventListener("beforeunload", warn);
    return () => removeEventListener("beforeunload", warn);
  }, [dirty]);

  const picker = useFilePicker(async (file) => {
    if (dirty && !confirm("Replace what is in the editor with this file?")) return;
    setBusy(true);
    try {
      const { doc } = (await convert(file, { micro_theme: mtId })) as { doc: RichDoc };
      begin(doc, file.name);
    } catch (e) {
      toast((e as Error).message, "error");
    } finally {
      setBusy(false);
    }
  });

  async function save() {
    setBusy(true);
    try {
      await saveNote(mtId, kind, body, status);
      setDirty(false);
      setEditing(false);
      setFrom("");
      toast(`${kindLabel} saved${status === "draft" ? " as a draft (hidden from students)" : ""}`, "success");
      router.replace(location.pathname + location.search.replace(/[?&]edit=1/, ""), { scroll: false });
      router.refresh();
    } catch (e) {
      toast((e as Error).message, "error");
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="note-admin">
      <div className="note-admin-bar" role="toolbar" aria-label={`Admin: ${kindLabel} for ${title}`}>
        <span className="note-admin-label">Admin</span>
        {note && !editing && <StatusBadge status={note.status} />}
        {editing && from && <span className="note-admin-from">From {from}: check, then Save</span>}
        <span className="spacer" />
        <button type="button" className="mini-btn" onClick={picker.open} disabled={busy}>
          <FileUp size={14} aria-hidden /> Upload
        </button>
        {!editing ? (
          <button type="button" className="mini-btn" onClick={() => begin(note?.body ?? EMPTY)}>
            <Pencil size={14} aria-hidden /> Edit
          </button>
        ) : (
          <>
            <select
              className="select note-admin-status"
              value={status}
              aria-label="Who sees it"
              onChange={(e) => {
                setStatus(e.target.value as Status);
                setDirty(true);
              }}
            >
              <option value="published">Published</option>
              <option value="draft">Draft (hidden)</option>
            </select>
            <button
              type="button"
              className="mini-btn"
              onClick={() => {
                if (dirty && !confirm("Leave without saving? The changes will be lost.")) return;
                setEditing(false);
                setDirty(false);
                setFrom("");
              }}
              disabled={busy}
            >
              <X size={14} aria-hidden /> Cancel
            </button>
            <button type="button" className="btn btn-primary btn-sm" onClick={save} disabled={busy || (!dirty && !!note)}>
              <Save size={15} aria-hidden /> {busy ? "Saving…" : "Save"}
            </button>
          </>
        )}
        {picker.el}
      </div>

      {editing ? (
        <div className="note-admin-editor">
          <RichEditor
            key={version}
            label={`${kindLabel} for ${title}`}
            value={body}
            placeholder={`Write the ${kindLabel.toLowerCase()} for this topic…`}
            onChange={(doc) => {
              setBody(doc);
              setDirty(true);
            }}
          />
          <div className="note-admin-foot">
            <a href={fullEditorHref} className="link small">
              Videos and glossary for this topic
            </a>
            <span className="spacer" />
            {note && (
              <button type="button" className="mini-btn danger" onClick={() => setConfirmDelete(true)} disabled={busy}>
                <Trash2 size={14} aria-hidden /> Delete these notes
              </button>
            )}
          </div>
        </div>
      ) : (
        children
      )}

      {confirmDelete && (
        <ConfirmDialog
          title={`Delete the ${kindLabel.toLowerCase()} of this topic?`}
          message="Students stop seeing them at once. This can't be undone."
          onClose={() => setConfirmDelete(false)}
          onConfirm={async () => {
            try {
              await clientApi(`/manage/micro-themes/${mtId}/notes/${kind}/`, { method: "DELETE" });
              setConfirmDelete(false);
              setEditing(false);
              setDirty(false);
              toast("Notes deleted", "success");
              router.refresh();
            } catch (e) {
              toast((e as Error).message, "error");
            }
          }}
        />
      )}
    </div>
  );
}

/** Upload and Edit at the end of a sub-topic's line in the topic list: both open its page in the editor. */
export function TopicLineAdmin({ mtId, kind, href, title }: { mtId: number; kind: NoteKind; href: string; title: string }) {
  const toast = useToast();
  const router = useRouter();
  const [busy, setBusy] = useState(false);
  const editHref = `${href}&edit=1`;
  const picker = useFilePicker(async (file) => {
    setBusy(true);
    try {
      const { doc } = (await convert(file, { micro_theme: mtId })) as { doc: RichDoc };
      try {
        sessionStorage.setItem(stashKey(mtId, kind), JSON.stringify({ doc, file: file.name }));
      } catch {
        toast("This browser can't hold the file for the editor: upload it on the topic's page instead.", "error");
        return;
      }
      router.push(editHref);
    } catch (e) {
      toast((e as Error).message, "error");
    } finally {
      setBusy(false);
    }
  });
  return (
    <span className="tl-admin" role="group" aria-label={`Admin: ${title}`}>
      <button type="button" className="mini-btn" onClick={picker.open} disabled={busy} title="Upload a Word file for this topic">
        <FileUp size={14} aria-hidden /> {busy ? "Reading…" : "Upload"}
      </button>
      <button type="button" className="mini-btn" onClick={() => router.push(editHref)} title="Edit this topic's notes">
        <Pencil size={14} aria-hidden /> Edit
      </button>
      {picker.el}
    </span>
  );
}

type Split = {
  sections: { micro_theme: { id: number; code: string; title: string }; heading: string; doc: RichDoc; words: number }[];
  missing: { id: number; title: string }[];
  unplaced: string[];
};

/**
 * Upload for a whole chapter: one Word file with a heading for each sub-topic. It shows which part of the file goes
 * to which sub-topic (and what is left over) before anything is saved; Save writes them all.
 */
export function ChapterUpload({
  topicId,
  title,
  kind,
  kindLabel,
  written,
}: {
  topicId: number;
  title: string;
  kind: NoteKind;
  kindLabel: string;
  written: number[];
}) {
  const toast = useToast();
  const router = useRouter();
  const [busy, setBusy] = useState(false);
  const [file, setFile] = useState("");
  const [split, setSplit] = useState<Split | null>(null);
  const [status, setStatus] = useState<Status>("published");
  const picker = useFilePicker(async (f) => {
    setBusy(true);
    try {
      setSplit((await convert(f, { topic: topicId })) as Split);
      setFile(f.name);
    } catch (e) {
      toast((e as Error).message, "error");
    } finally {
      setBusy(false);
    }
  });

  async function saveAll() {
    if (!split) return;
    setBusy(true);
    let done = 0;
    try {
      for (const s of split.sections) {
        await saveNote(s.micro_theme.id, kind, s.doc, status);
        done++;
      }
      toast(`${kindLabel}: ${done} topic${done === 1 ? "" : "s"} saved`, "success");
      setSplit(null);
      router.refresh();
    } catch (e) {
      toast(`${done} saved, then: ${(e as Error).message}`, "error");
      router.refresh();
    } finally {
      setBusy(false);
    }
  }

  const replacing = split?.sections.filter((s) => written.includes(s.micro_theme.id)).length ?? 0;
  return (
    <>
      <button type="button" className="mini-btn" onClick={picker.open} disabled={busy} title="Upload a Word file with this chapter's topics">
        <FileUp size={14} aria-hidden /> {busy && !split ? "Reading…" : "Upload chapter"}
      </button>
      {picker.el}
      {split && (
        <Modal
          title={`Upload to “${title}”`}
          wide
          onClose={() => !busy && setSplit(null)}
          footer={
            <>
              <select className="select" style={{ width: "auto" }} value={status} onChange={(e) => setStatus(e.target.value as Status)} aria-label="Who sees it">
                <option value="published">Published</option>
                <option value="draft">Draft (hidden)</option>
              </select>
              <span className="spacer" />
              <button type="button" className="btn btn-ghost" onClick={() => setSplit(null)} disabled={busy}>
                Cancel
              </button>
              <button type="button" className="btn btn-primary" onClick={saveAll} disabled={busy}>
                <Save size={16} aria-hidden /> {busy ? "Saving…" : `Save ${split.sections.length} topic${split.sections.length === 1 ? "" : "s"}`}
              </button>
            </>
          }
        >
          <p className="muted small" style={{ marginTop: 0 }}>
            {file} · {kindLabel}. Each part of the file goes to the topic its heading names, word for word.
            {replacing > 0 && (
              <>
                {" "}
                <b>
                  {replacing} topic{replacing === 1 ? " already has" : "s already have"} notes: they are replaced.
                </b>
              </>
            )}
          </p>
          <ol className="upload-split">
            {split.sections.map((s) => (
              <li key={s.micro_theme.id}>
                <b>{s.micro_theme.title}</b>
                <span className="muted small">
                  from “{s.heading}” · {s.words} words
                  {written.includes(s.micro_theme.id) && " · replaces the notes there"}
                </span>
              </li>
            ))}
          </ol>
          {split.missing.length > 0 && (
            <p className="small">
              <b>Not in this file</b> (left as they are): {split.missing.map((m) => m.title).join(" · ")}
            </p>
          )}
          {split.unplaced.length > 0 && (
            <p className="small" style={{ color: "var(--warning)" }}>
              <b>Not placed</b> (no topic heading above it): {split.unplaced.join(" · ")}
            </p>
          )}
        </Modal>
      )}
    </>
  );
}
