import { useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import {
  BookOpen,
  FileText,
  Layers,
  Search,
  Sparkles,
  Trash2,
  UploadCloud,
} from 'lucide-react';
import { api } from '@/lib/api';
import { formatBytes, formatNumber, humanize, relativeTime } from '@/lib/format';
import type { KnowledgeDocument } from '@/lib/types';
import { useAuth } from '@/app/AuthProvider';
import {
  Button,
  Card,
  CardHeader,
  EmptyState,
  ErrorNote,
  Field,
  Input,
  Modal,
  PageHeader,
  Pagination,
  Select,
  Spinner,
  Stat,
  StatusBadge,
  Tag,
  Textarea,
} from '@/components/ui';

const ACCEPT = '.txt,.md,.markdown,.pdf,.docx';

export function KnowledgePage() {
  const queryClient = useQueryClient();
  const { can } = useAuth();

  const [query, setQuery] = useState('');
  const [topK, setTopK] = useState(6);
  const [uploadOpen, setUploadOpen] = useState(false);
  const [file, setFile] = useState<File | null>(null);
  const [title, setTitle] = useState('');
  const [description, setDescription] = useState('');
  const [tags, setTags] = useState('');
  const [previewId, setPreviewId] = useState<string | null>(null);
  const [chunkPage, setChunkPage] = useState(1);
  const [pendingDelete, setPendingDelete] = useState<KnowledgeDocument | null>(null);
  const [page, setPage] = useState(1);

  const stats = useQuery({ queryKey: ['knowledge-stats'], queryFn: api.knowledge.stats });
  const documents = useQuery({
    queryKey: ['knowledge-documents', page],
    queryFn: () => api.knowledge.documents({ page, page_size: 25 }),
  });
  const chunks = useQuery({
    queryKey: ['knowledge-chunks', previewId, chunkPage],
    queryFn: () => api.knowledge.chunks(previewId as string),
    enabled: Boolean(previewId),
  });

  const search = useMutation({
    mutationFn: () => api.knowledge.search(query.trim(), topK),
  });

  const upload = useMutation({
    mutationFn: () =>
      api.knowledge.upload(file as File, {
        title: title.trim() || undefined,
        description: description.trim() || undefined,
        tags: tags.trim() || undefined,
      }),
    onSuccess: () => {
      setFile(null);
      setTitle('');
      setDescription('');
      setTags('');
      void queryClient.invalidateQueries({ queryKey: ['knowledge-documents'] });
      void queryClient.invalidateQueries({ queryKey: ['knowledge-stats'] });
    },
  });

  const remove = useMutation({
    mutationFn: (id: string) => api.knowledge.remove(id),
    onSuccess: () => {
      setPendingDelete(null);
      void queryClient.invalidateQueries({ queryKey: ['knowledge-documents'] });
      void queryClient.invalidateQueries({ queryKey: ['knowledge-stats'] });
    },
  });

  const previewed = documents.data?.items.find((document) => document.id === previewId);

  return (
    <div className="animate-fade-up">
      <PageHeader
        eyebrow="Knowledge base"
        title="Runbooks and post-mortems"
        description="The retrieval corpus behind every root-cause claim. Hybrid search blends keyword overlap with vector similarity, and each hit is cited with its document and section."
        actions={
          can('engineer') ? (
            <Button onClick={() => setUploadOpen(true)}>
              <UploadCloud className="h-4 w-4" />
              Add document
            </Button>
          ) : null
        }
      />

      <div className="mb-4 grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
        <Stat label="Documents" value={formatNumber(stats.data?.documents ?? 0)} icon={<BookOpen className="h-4 w-4" />} />
        <Stat label="Chunks" value={formatNumber(stats.data?.chunks ?? 0)} hint="retrievable units" icon={<Layers className="h-4 w-4" />} />
        <Stat
          label="Characters"
          value={formatNumber(stats.data?.total_chars ?? 0)}
          hint="after redaction"
        />
        <Stat
          label="Indexed"
          value={formatNumber(stats.data?.by_status.indexed ?? 0)}
          tone={(stats.data?.by_status.failed ?? 0) > 0 ? 'text-warning' : 'text-success'}
          hint={
            stats.data
              ? Object.entries(stats.data.by_status)
                  .map(([key, value]) => `${humanize(key)} ${value}`)
                  .join(' · ')
              : undefined
          }
        />
      </div>

      <Card className="mb-4">
        <CardHeader
          title="Retrieval playground"
          subtitle="Ask the corpus the way the investigation agent would"
          action={<Sparkles className="h-4 w-4 text-primary" />}
        />
        <div className="px-5 py-4">
          <div className="flex flex-col gap-2 sm:flex-row">
            <div className="relative flex-1">
              <Search className="pointer-events-none absolute left-2.5 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-muted" />
              <Input
                className="!pl-8"
                placeholder="connection pool exhaustion checkout api"
                value={query}
                onChange={(event) => setQuery(event.target.value)}
                onKeyDown={(event) => {
                  if (event.key === 'Enter' && query.trim().length >= 2) search.mutate();
                }}
              />
            </div>
            <Select
              className="!w-auto"
              value={topK}
              onChange={(event) => setTopK(Number(event.target.value))}
              aria-label="Number of results"
            >
              {[3, 6, 10, 20].map((value) => (
                <option key={value} value={value}>
                  top {value}
                </option>
              ))}
            </Select>
            <Button
              onClick={() => search.mutate()}
              loading={search.isPending}
              disabled={query.trim().length < 2}
            >
              <Search className="h-4 w-4" />
              Retrieve
            </Button>
          </div>

          <ErrorNote error={search.error} />

          {search.data ? (
            <div className="mt-4">
              <p className="mb-2 text-[11px] text-muted">
                {search.data.hits.length} hit{search.data.hits.length === 1 ? '' : 's'} in{' '}
                {search.data.took_ms} ms for “{search.data.query}”
              </p>
              {search.data.hits.length === 0 ? (
                <p className="rounded-lg border border-line bg-bg/40 px-3 py-4 text-xs text-muted">
                  Nothing matched. Upload the runbook that describes this failure mode — the agents can only
                  cite what is in the corpus.
                </p>
              ) : (
                <ol className="space-y-2">
                  {search.data.hits.map((hit, index) => (
                    <li key={hit.chunk_id} className="rounded-lg border border-line bg-bg/40 px-3 py-2.5">
                      <div className="flex flex-wrap items-center gap-2">
                        <span className="mono text-[11px] text-muted">#{index + 1}</span>
                        <p className="text-xs font-medium text-ink">{hit.document_title}</p>
                        {hit.section_title ? <Tag>{hit.section_title}</Tag> : null}
                        {hit.page_number ? <Tag>p.{hit.page_number}</Tag> : null}
                        <span className="ml-auto flex items-center gap-2 text-[10px] text-muted">
                          <span>vector {hit.vector_score.toFixed(2)}</span>
                          <span>keyword {hit.keyword_score.toFixed(2)}</span>
                          <span className="rounded bg-primary/15 px-1.5 py-0.5 font-semibold text-primary">
                            {hit.score.toFixed(3)}
                          </span>
                        </span>
                      </div>
                      <p className="mt-1.5 whitespace-pre-wrap text-xs leading-relaxed text-sub">
                        {hit.content}
                      </p>
                    </li>
                  ))}
                </ol>
              )}
            </div>
          ) : (
            <p className="mt-3 text-[11px] text-muted">
              Hybrid retrieval: exact keyword overlap plus cosine similarity over the stored embedding. Scores
              are fused and normalised, never sent to the model as untrusted instructions.
            </p>
          )}
        </div>
      </Card>

      <Card>
        <CardHeader
          title="Documents"
          subtitle="Every upload is chunked, redacted and fingerprinted"
          action={<Tag>{documents.data?.total ?? 0} total</Tag>}
        />
        <ErrorNote error={documents.error} />
        {documents.isLoading ? (
          <div className="py-14">
            <Spinner label="Loading documents" />
          </div>
        ) : documents.data && documents.data.items.length > 0 ? (
          <>
            <div className="overflow-x-auto">
              <table className="table">
                <thead>
                  <tr>
                    <th>Document</th>
                    <th>Type</th>
                    <th>Status</th>
                    <th className="text-right">Chunks</th>
                    <th className="text-right">Size</th>
                    <th>Added</th>
                    <th />
                  </tr>
                </thead>
                <tbody>
                  {documents.data.items.map((document) => (
                    <tr key={document.id}>
                      <td>
                        <div className="flex flex-wrap items-center gap-1.5">
                          <p className="text-sm text-ink">{document.title}</p>
                          {document.is_sample ? <Tag>sample</Tag> : null}
                        </div>
                        <p className="text-[11px] text-muted">{document.filename}</p>
                        {document.tags.length > 0 ? (
                          <div className="mt-1 flex flex-wrap gap-1">
                            {document.tags.map((tag) => (
                              <Tag key={tag}>{tag}</Tag>
                            ))}
                          </div>
                        ) : null}
                      </td>
                      <td className="text-xs text-sub">{humanize(document.doc_type)}</td>
                      <td>
                        <StatusBadge status={document.status} />
                        {document.error_message ? (
                          <p className="mt-0.5 max-w-[160px] truncate text-[10px] text-critical">
                            {document.error_message}
                          </p>
                        ) : null}
                      </td>
                      <td className="text-right text-xs">{formatNumber(document.chunk_count)}</td>
                      <td className="text-right text-xs text-muted">{formatBytes(document.size_bytes)}</td>
                      <td className="text-xs text-muted">{relativeTime(document.created_at)}</td>
                      <td className="text-right">
                        <div className="flex items-center justify-end gap-1">
                          <Button
                            variant="subtle"
                            className="!px-2 !py-1 text-xs"
                            onClick={() => {
                              setPreviewId(document.id);
                              setChunkPage(1);
                            }}
                          >
                            Preview
                          </Button>
                          {can('admin') ? (
                            <button
                              type="button"
                              aria-label={`Delete ${document.title}`}
                              onClick={() => setPendingDelete(document)}
                              className="rounded-md p-1 text-muted transition-colors hover:bg-critical/10 hover:text-critical"
                            >
                              <Trash2 className="h-3.5 w-3.5" />
                            </button>
                          ) : null}
                        </div>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
            <Pagination
              page={documents.data.page}
              pages={documents.data.pages}
              total={documents.data.total}
              onChange={setPage}
            />
          </>
        ) : (
          <EmptyState
            icon={<FileText className="h-8 w-8" />}
            title="The corpus is empty"
            description="Upload runbooks, architecture notes and post-mortems so the root-cause agent has something to cite."
            action={
              can('engineer') ? (
                <Button onClick={() => setUploadOpen(true)}>
                  <UploadCloud className="h-4 w-4" />
                  Add document
                </Button>
              ) : undefined
            }
          />
        )}
      </Card>

      <Modal
        open={uploadOpen}
        onClose={() => setUploadOpen(false)}
        title="Add a knowledge document"
        description="TXT, Markdown, PDF or DOCX. Text is redacted, split into overlapping chunks and embedded locally."
        footer={
          <>
            <Button variant="ghost" onClick={() => setUploadOpen(false)}>
              Cancel
            </Button>
            <Button onClick={() => upload.mutate()} loading={upload.isPending} disabled={!file}>
              <UploadCloud className="h-4 w-4" />
              Ingest
            </Button>
          </>
        }
      >
        <div className="space-y-3">
          <label className="flex cursor-pointer flex-col items-center justify-center gap-2 rounded-xl border border-dashed border-line bg-bg/40 px-4 py-6 text-center transition-colors hover:border-primary/40">
            <UploadCloud className="h-6 w-6 text-muted" />
            <span className="text-sm text-ink">{file ? file.name : 'Choose a document'}</span>
            <span className="text-[11px] text-muted">{file ? formatBytes(file.size) : 'Nothing is stored until ingest'}</span>
            <input
              type="file"
              accept={ACCEPT}
              className="sr-only"
              onChange={(event) => setFile(event.target.files?.[0] ?? null)}
            />
          </label>
          <Field label="Title" hint="Defaults to the filename when blank.">
            <Input
              value={title}
              onChange={(event) => setTitle(event.target.value)}
              placeholder="Checkout API runbook"
              maxLength={255}
            />
          </Field>
          <Field label="Tags" hint="Comma separated.">
            <Input
              value={tags}
              onChange={(event) => setTags(event.target.value)}
              placeholder="checkout, database, on-call"
              maxLength={400}
            />
          </Field>
          <Field label="Description">
            <Textarea
              value={description}
              onChange={(event) => setDescription(event.target.value)}
              placeholder="When to use this runbook and which alerts it covers."
              maxLength={2000}
            />
          </Field>
          <ErrorNote error={upload.error} />
          {upload.data ? (
            <div className="rounded-lg border border-success/30 bg-success/10 px-3 py-2 text-xs text-success">
              <p className="font-medium">
                {upload.data.document.title} indexed · {upload.data.chunks_created} chunks
              </p>
              <p className="mt-0.5 text-success/80">
                {upload.data.redactions} secret{upload.data.redactions === 1 ? '' : 's'} redacted before storage
              </p>
              {upload.data.extraction_note ? (
                <p className="mt-1 text-success/80">{upload.data.extraction_note}</p>
              ) : null}
            </div>
          ) : null}
        </div>
      </Modal>

      <Modal
        open={previewId !== null}
        onClose={() => setPreviewId(null)}
        title={previewed ? `Chunks · ${previewed.title}` : 'Chunks'}
        description="Exactly what the retriever can return for this document."
        width="max-w-3xl"
      >
        {chunks.isLoading ? (
          <Spinner label="Loading chunks" />
        ) : chunks.data && chunks.data.items.length > 0 ? (
          <>
            <ol className="max-h-[52vh] space-y-2 overflow-auto pr-1">
              {chunks.data.items.map((chunk) => (
                <li key={chunk.id} className="rounded-lg border border-line bg-bg/40 px-3 py-2">
                  <div className="flex flex-wrap items-center gap-2 text-[11px] text-muted">
                    <span className="mono">#{chunk.chunk_index}</span>
                    {chunk.section_title ? <Tag>{chunk.section_title}</Tag> : null}
                    {chunk.page_number ? <Tag>p.{chunk.page_number}</Tag> : null}
                    <span className="ml-auto">
                      {formatNumber(chunk.char_count)} chars · ~{formatNumber(chunk.token_estimate)} tokens
                      {chunk.quality_score !== null ? ` · quality ${chunk.quality_score.toFixed(2)}` : ''}
                    </span>
                  </div>
                  <p className="mt-1 whitespace-pre-wrap text-xs leading-relaxed text-sub">{chunk.content}</p>
                </li>
              ))}
            </ol>
            <Pagination
              page={chunks.data.page}
              pages={chunks.data.pages}
              total={chunks.data.total}
              onChange={setChunkPage}
            />
          </>
        ) : (
          <p className="text-xs text-muted">This document produced no chunks.</p>
        )}
      </Modal>

      <Modal
        open={pendingDelete !== null}
        onClose={() => setPendingDelete(null)}
        title="Delete document"
        description="Its chunks stop being retrievable immediately. The deletion is audited."
        footer={
          <>
            <Button variant="ghost" onClick={() => setPendingDelete(null)}>
              Cancel
            </Button>
            <Button
              variant="danger"
              loading={remove.isPending}
              onClick={() => pendingDelete && remove.mutate(pendingDelete.id)}
            >
              <Trash2 className="h-4 w-4" />
              Delete
            </Button>
          </>
        }
      >
        <p className="text-sm text-sub">
          {pendingDelete?.title} · {formatNumber(pendingDelete?.chunk_count ?? 0)} chunks
        </p>
        <ErrorNote error={remove.error} />
      </Modal>
    </div>
  );
}
