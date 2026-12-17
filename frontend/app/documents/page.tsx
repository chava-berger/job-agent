"use client";

import { useEffect, useState } from "react";
import { api, type DocumentOut } from "@/lib/api";
import DocumentCard from "@/app/components/DocumentCard";

export default function DocumentsPage() {
  const [docs, setDocs] = useState<DocumentOut[] | null>(null);
  const [error, setError] = useState("");

  useEffect(() => { api.listDocuments().then(setDocs).catch((e) => setError(e.message)); }, []);

  return (
    <div className="space-y-6">
      <h1 className="text-2xl font-bold">מסמכים</h1>
      {error && <div className="card border-red-200 bg-red-50 text-sm text-red-700">{error}</div>}
      {docs?.length === 0 && <div className="card text-sm text-slate-600">עדיין לא נוצרו מסמכים.</div>}
      {docs?.map((d) => (
        <DocumentCard key={d.id} doc={d}
                      onChange={(nd) => setDocs((x) => x!.map((y) => (y.id === nd.id ? nd : y)))}
                      onDelete={(id) => setDocs((x) => x!.filter((y) => y.id !== id))} />
      ))}
    </div>
  );
}
