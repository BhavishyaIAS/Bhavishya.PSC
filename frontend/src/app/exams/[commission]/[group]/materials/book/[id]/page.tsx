import type { Metadata } from "next";
import { notFound } from "next/navigation";

import { PdfReader } from "@/components/PdfReader";
import { trackPath } from "@/lib/format";
import { load, requireUser } from "@/lib/server-api";
import type { Material } from "@/lib/types";

export const metadata: Metadata = { title: "Prelims Notes" };

/** A notes book (a PDF) read as it is: the pages in one scroll, its contents down the left. */
export default async function BookPage(props: PageProps<"/exams/[commission]/[group]/materials/book/[id]">) {
  const { commission, group, id } = await props.params;
  if (!/^\d+$/.test(id)) notFound();
  await requireUser(`${trackPath(commission, group, "materials")}/book/${id}`);
  const { results } = await load<{ results: Material[] }>(`/tracks/${commission}/${group}/materials/`);
  const book = results.find((m) => m.id === Number(id) && isPdf(m));
  if (!book) notFound();
  return (
    <div className="pdf-book">
      <div className="flow-head">
        <h2 className="flow-title">{book.title}</h2>
      </div>
      <PdfReader id={book.id} title={book.title} />
    </div>
  );
}

function isPdf(m: Material) {
  return m.content_type === "application/pdf" || /\.pdf$/i.test(m.original_filename);
}
