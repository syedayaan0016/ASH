import React, { useEffect, useState } from 'react';
import { Badge, Button, Card, ConfirmDialog, EmptyState, Icon, Input, Skeleton } from '../components/Glass';
import { AppLayout, navigate, PageHead } from '../components/Layout';
import { api, downloadBlob } from '../lib/api';
import { useApp } from '../lib/store';
import type { DocumentRecord } from '../lib/types';

interface ExportRecord {
  id: string; document_id: string; document_title: string; filename: string; created_at: string; download_url: string;
}

export function Library() {
  const { notify } = useApp();
  const [documents, setDocuments] = useState<DocumentRecord[] | null>(null);
  const [exports, setExports] = useState<ExportRecord[]>([]);
  const [query, setQuery] = useState('');
  const [tab, setTab] = useState<'documents' | 'downloads'>('documents');
  const [toDelete, setToDelete] = useState<DocumentRecord | null>(null);

  const load = () => {
    void api<{ documents: DocumentRecord[] }>('/api/documents').then((d) => setDocuments(d.documents)).catch(() => setDocuments([]));
    void api<{ exports: ExportRecord[] }>('/api/exports').then((d) => setExports(d.exports)).catch(() => {});
  };
  useEffect(load, []);

  const remove = async () => {
    if (!toDelete) return;
    try {
      await api(`/api/documents/${toDelete.id}`, { method: 'DELETE' });
      notify('Document deleted.', 'success');
      load();
    } catch (err: any) { notify(err.message || 'Delete failed', 'error'); }
    finally { setToDelete(null); }
  };

  const filtered = (documents || []).filter((doc) =>
    `${doc.title} ${doc.subject} ${doc.filename}`.toLowerCase().includes(query.toLowerCase()));

  return <AppLayout title="My documents" subtitle="Everything you have uploaded, in one place"
    actions={<Button variant="primary" size="sm" onClick={() => navigate('/app/study')}><Icon name="plus" size={16} /> New</Button>}>
    <PageHead title="My documents" subtitle="Open an existing study set or download a revision PDF."
      action={<Button onClick={() => navigate('/app/study')}><Icon name="upload" size={17} /> Upload paper</Button>} />
    <div className="glass-tab-bar" style={{ maxWidth: 360, marginBottom: 20 }}>
      <button className={`glass-tab-bar__tab ${tab === 'documents' ? 'glass-tab-bar__tab--active' : ''}`} onClick={() => setTab('documents')}>Documents</button>
      <button className={`glass-tab-bar__tab ${tab === 'downloads' ? 'glass-tab-bar__tab--active' : ''}`} onClick={() => setTab('downloads')}>Download history</button>
    </div>

    {tab === 'documents' && <>
      <div className="filter-bar">
        <Input value={query} onChange={(e) => setQuery(e.target.value)} placeholder="Search documents or subjects…" aria-label="Search documents" />
        <span className="dim tiny">{filtered.length} document{filtered.length === 1 ? '' : 's'}</span>
      </div>
      {documents === null ? <div className="grid grid--3">{[1, 2, 3].map((i) => <Card key={i}><Skeleton height={18} width="70%" /><Skeleton height={14} width="40%" /><Skeleton height={40} /></Card>)}</div>
        : filtered.length === 0 ? <Card><EmptyState icon="folder" title={documents.length ? 'No matches' : 'Your library is empty'}
          message={documents.length ? 'Try a different search term.' : 'Upload a question paper to create your first study set.'}
          action={<Button variant="primary" onClick={() => navigate('/app/study')}>Upload a question paper</Button>} /></Card>
        : <div className="grid grid--3">
          {filtered.map((doc) => <Card key={doc.id} className="glass-doc-card">
            <div className="glass-doc-card__row">
              <div className="glass-doc-card__icon"><Icon name="file" size={20} /></div>
              <Badge tone={doc.status === 'ready' ? 'success' : doc.status === 'extracted' ? 'warning' : 'muted'} dot>{doc.status}</Badge>
            </div>
            <strong style={{ fontSize: '0.98rem', lineHeight: 1.4 }}>{doc.title}</strong>
            <div className="glass-doc-card__meta">{doc.subject} · {doc.question_count} questions · {(doc.size_bytes / 1024).toFixed(0)} KB</div>
            <div className="row">
              <Button size="sm" variant="primary" onClick={() => navigate(`/app/study/${doc.id}`)}>
                <Icon name="edit" size={15} /> {doc.status === 'ready' ? 'Open editor' : 'Continue'}
              </Button>
              <span className="spacer" />
              <Button size="sm" variant="subtle" icon onClick={() => setToDelete(doc)} aria-label={`Delete ${doc.title}`}><Icon name="x" size={16} /></Button>
            </div>
            <div className="dim tiny">Uploaded {new Date(doc.created_at).toLocaleDateString('en-IN')}</div>
          </Card>)}
        </div>}
    </>}

    {tab === 'downloads' && <Card className="glass-card--flush">
      {exports.length === 0 ? <EmptyState icon="download" title="No downloads yet" message="Export a revision PDF from the answer editor and it will appear here." />
        : <div className="table-wrap" style={{ border: 0 }}>
          <table className="data-table">
            <thead><tr><th>Document</th><th>File</th><th>Date</th><th></th></tr></thead>
            <tbody>{exports.map((item) => <tr key={item.id}>
              <td><strong>{item.document_title}</strong></td>
              <td className="mono tiny">{item.filename}</td>
              <td>{new Date(item.created_at).toLocaleString('en-IN')}</td>
              <td><Button size="sm" variant="subtle" onClick={() => void api<Blob>(item.download_url, { raw: true })
                .then((blob) => downloadBlob(blob, item.filename)).catch((e) => notify(e.message, 'error'))}>
                <Icon name="download" size={15} /> Download
              </Button></td>
            </tr>)}</tbody>
          </table>
        </div>}
    </Card>}

    <ConfirmDialog open={!!toDelete} onClose={() => setToDelete(null)} onConfirm={remove}
      title="Delete this document?" message={`“${toDelete?.title || ''}” and all of its extracted questions and answers will be permanently removed.`}
      confirmLabel="Delete document" />
  </AppLayout>;
}
