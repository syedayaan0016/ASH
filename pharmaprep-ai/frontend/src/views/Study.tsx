import React, { useEffect, useMemo, useState } from 'react';
import { AnimatePresence, motion } from 'motion/react';
import { Badge, Button, Card, ConfirmDialog, Field, Icon, Input, Modal, Select, Spinner, Textarea, UploadZone, EmptyState } from '../components/Glass';
import { AppLayout, navigate, PageHead } from '../components/Layout';
import { api, downloadBlob, fileToBase64 } from '../lib/api';
import { useMotion } from '../lib/motion';
import { useApp } from '../lib/store';
import type { DocumentRecord, Question } from '../lib/types';

const qtypeLabel: Record<string, string> = {
  mcq: 'MCQ', fill_blank: 'Fill in the blank', definition: 'Definition',
  difference: 'Difference', explanatory: 'Explanatory', short: 'Short answer',
};

type Phase = 'empty' | 'uploading' | 'extracting' | 'review' | 'generating' | 'ready' | 'error';

const PHASE_COPY: Record<string, { title: string; text: string }> = {
  uploading: { title: 'Uploading your paper', text: 'Sending your file securely to your account.' },
  extracting: { title: 'Extracting questions', text: 'Reading the document and preserving the original question order.' },
  generating: { title: 'Preparing answer drafts', text: 'Building structured drafts based on each question and its marks.' },
};

function Stepper({ step }: { step: number }) {
  const labels = ['Upload', 'Extract', 'Review', 'Drafts'];
  return <div className="stepper" aria-label="Study setup progress">
    {labels.map((label, i) => <React.Fragment key={label}>
      {i > 0 && <span className="stepper__line" />}
      <div className={`stepper__item ${i + 1 === step ? 'stepper__item--active' : ''} ${i + 1 < step ? 'stepper__item--done' : ''}`}>
        <span className="stepper__num">{i + 1 < step ? <Icon name="check" size={13} /> : i + 1}</span>{label}
      </div>
    </React.Fragment>)}
  </div>;
}

export function StudyUpload() {
  const { config, notify } = useApp();
  const motionApi = useMotion();
  const [phase, setPhase] = useState<Phase>('empty');
  const [file, setFile] = useState<File | null>(null);
  const [title, setTitle] = useState('');
  const [subject, setSubject] = useState('Pharmacology');
  const [docId, setDocId] = useState<string | null>(null);
  const [questions, setQuestions] = useState<Question[]>([]);
  const [warnings, setWarnings] = useState<string[]>([]);
  const [error, setError] = useState('');
  const [dirtyQuestions, setDirtyQuestions] = useState<Record<string, { text: string; marks: number }>>({});

  const pickFile = (picked: File) => {
    setError(''); setWarnings([]);
    const limit = (config?.upload_limit_mb || 10) * 1024 * 1024;
    if (picked.size > limit) { setError(`That file is larger than the ${config?.upload_limit_mb || 10} MB limit.`); setPhase('error'); return; }
    setFile(picked);
    setTitle(picked.name.replace(/\.[^.]+$/, '').replace(/[_-]+/g, ' '));
    setPhase('empty');
  };

  const start = async () => {
    if (!file) return;
    setPhase('uploading'); setError('');
    try {
      const content_base64 = await fileToBase64(file);
      const created = await api<{ document: DocumentRecord }>('/api/documents', {
        method: 'POST',
        body: { filename: file.name, mime: file.type || 'application/octet-stream', content_base64,
                title: title.trim() || file.name, subject: subject.trim() || 'General Pharmacology' },
      });
      const id = created.document.id;
      setDocId(id);
      setPhase('extracting');
      const extracted = await api<{ warnings: string[]; question_count: number }>(`/api/documents/${id}/extract`, { method: 'POST' });
      setWarnings(extracted.warnings || []);
      const detail = await api<{ questions: Question[] }>(`/api/documents/${id}`);
      setQuestions(detail.questions);
      if (!detail.questions.length) {
        setError('No questions could be extracted from this file. Try a text-based PDF or a .txt file, then review the warnings below.');
        setPhase('error');
        return;
      }
      setPhase('review');
      notify(`${detail.questions.length} questions extracted — review them before generating drafts.`, 'success');
    } catch (err: any) {
      setError(err.message || 'Upload failed');
      setPhase('error');
    }
  };

  const generate = async () => {
    if (!docId) return;
    setPhase('generating'); setError('');
    try {
      await api(`/api/documents/${docId}/generate`, { method: 'POST', body: { force: true } });
      setPhase('ready');
      notify('Answer drafts are ready.', 'success');
      navigate(`/app/study/${docId}`);
    } catch (err: any) {
      setError(err.message || 'Could not generate drafts');
      setPhase('error');
    }
  };

  const editQuestion = async (question: Question) => {
    const draft = dirtyQuestions[question.id] || { text: question.text, marks: question.marks };
    setDirtyQuestions((prev) => ({ ...prev, [question.id]: draft }));
  };

  const saveQuestion = async (question: Question) => {
    const draft = dirtyQuestions[question.id];
    if (!draft) return;
    await api(`/api/questions/${question.id}`, { method: 'PATCH', body: draft });
    setQuestions((prev) => prev.map((q) => q.id === question.id ? { ...q, ...draft } : q));
    setDirtyQuestions((prev) => { const next = { ...prev }; delete next[question.id]; return next; });
    notify('Question updated.', 'success');
  };

  const step = phase === 'empty' || phase === 'uploading' ? 1 : phase === 'extracting' ? 2 : phase === 'review' ? 3 : 4;
  const busy = phase === 'uploading' || phase === 'extracting' || phase === 'generating';

  return <AppLayout title="Study" subtitle="Turn a question paper into revision notes">
    <PageHead title="Start a new study set" subtitle="Upload, review, then generate structured answer drafts." />
    <Stepper step={step} />
    <AnimatePresence mode="wait">
      <motion.div key={phase} initial={{ opacity: 0, y: 10 }} animate={{ opacity: 1, y: 0 }} exit={{ opacity: 0, y: -6 }}>
        {phase === 'empty' && <div className="grid grid--2" style={{ gridTemplateColumns: 'minmax(0, 1.5fr) minmax(0, 1fr)' }}>
          <Card>
            <UploadZone onFile={pickFile} accept=".pdf,.jpg,.jpeg,.png,.txt,.md,application/pdf,image/jpeg,image/png,text/plain" />
            <div className="grid grid--2" style={{ marginTop: 20 }}>
              <Field label="Title"><Input value={title} onChange={(e) => setTitle(e.target.value)} placeholder="e.g. Autonomic Pharmacology" /></Field>
              <Field label="Subject"><Select value={subject} onChange={(e) => setSubject(e.target.value)}>
                {['Pharmacology', 'Pharmaceutics', 'Medicinal Chemistry', 'Pharmacognosy', 'Pharmaceutical Analysis', 'General Pharmacology', 'Other'].map((s) => <option key={s}>{s}</option>)}
              </Select></Field>
            </div>
            <div className="row" style={{ marginTop: 20 }}>
              <Button variant="primary" size="lg" disabled={!file} onClick={() => void start()}>Extract questions <Icon name="chevron" size={17} /></Button>
              {file && <span className="muted tiny">{file.name} · {(file.size / 1024).toFixed(0)} KB</span>}
            </div>
          </Card>
          <Card>
            <h3 style={{ margin: '0 0 14px', fontSize: '1rem' }}>How it works</h3>
            {[
              ['1', 'Upload your paper', 'PDF, JPG, PNG or a plain text file.'],
              ['2', 'Review extracted questions', 'Check the order, marks and wording — you can correct them.'],
              ['3', 'Generate answer drafts', 'Structured outlines for 2.5, 5 and 10-mark answers.'],
              ['4', 'Edit and export', 'Write the final answers and download a clean revision PDF.'],
            ].map(([num, heading, text]) => <div key={num} className="row" style={{ alignItems: 'flex-start', marginBottom: 16 }}>
              <span className="question-row__num">{num}</span>
              <div><strong style={{ fontSize: '0.88rem' }}>{heading}</strong><div className="muted tiny">{text}</div></div>
            </div>)}
            <div className="announcement" style={{ marginBottom: 0 }}><Icon name="lock" size={16} />Drafts are clearly labelled and always marked for your review — we never invent references or facts.</div>
          </Card>
        </div>}

        {busy && <Card className="center" style={{ padding: '48px 24px' }}>
          <div className="processing-orbit">
            <span className="processing-orbit__ring" /><span className="processing-orbit__ring" /><span className="processing-orbit__ring" />
            <div className="processing-orbit__core"><Icon name={phase === 'uploading' ? 'upload' : phase === 'extracting' ? 'file' : 'sparkle'} size={22} /></div>
          </div>
          <h2 style={{ margin: '0 0 8px', fontSize: '1.3rem' }}>{PHASE_COPY[phase]?.title}</h2>
          <p className="muted" style={{ margin: '0 auto', maxWidth: 440 }}>{PHASE_COPY[phase]?.text}</p>
          <div style={{ marginTop: 20 }}><Spinner label="Working on your document…" /></div>
          <p className="dim tiny" style={{ marginTop: 18 }}>This reflects the real step currently running. Nothing is simulated.</p>
        </Card>}

        {phase === 'review' && <Card>
          <div className="section-head" style={{ marginTop: 0 }}>
            <h2>Review {questions.length} extracted questions</h2>
            <Badge tone={warnings.length ? 'warning' : 'success'} dot>{warnings.length ? `${warnings.length} notice${warnings.length > 1 ? 's' : ''}` : 'Looking good'}</Badge>
          </div>
          {warnings.map((warning, i) => <div key={i} className="announcement" style={{ marginBottom: 10 }}><Icon name="alert" size={16} />{warning}</div>)}
          <div className="question-list" style={{ marginTop: 16 }}>
            {questions.map((question) => {
              const draft = dirtyQuestions[question.id];
              const current = draft || { text: question.text, marks: question.marks };
              const changed = !!draft;
              return <div key={question.id} className="question-row" style={{ flexDirection: 'column', alignItems: 'stretch', gap: 10 }}>
                <div className="row">
                  <span className="question-row__num">{question.position}</span>
                  <Badge tone="muted">{qtypeLabel[question.qtype] || question.qtype}</Badge>
                  <Badge tone={question.readable ? 'muted' : 'error'}>{question.readable ? `${current.marks} marks` : 'Unreadable — check'}</Badge>
                  <span className="spacer" />
                  {changed && <Button size="sm" variant="subtle" onClick={() => void saveQuestion(question)}>Save change</Button>}
                </div>
                <Textarea value={current.text} onChange={(e) => void editQuestion({ ...question, text: e.target.value })}
                  aria-label={`Question ${question.position} text`} style={{ minHeight: 70 }} />
                <div className="row">
                  <span className="dim tiny" style={{ width: 60 }}>Marks</span>
                  <Input type="number" min={0.5} max={100} step={0.5} value={current.marks}
                    onChange={(e) => void editQuestion({ ...question, marks: Number(e.target.value) })} style={{ width: 100 }} />
                  <span className="dim tiny">Confidence: {Math.round(question.confidence * 100)}%</span>
                </div>
              </div>;
            })}
          </div>
          <div className="row" style={{ marginTop: 20 }}>
            <Button variant="primary" size="lg" onClick={() => void generate()}><Icon name="sparkle" size={18} /> Generate answer drafts</Button>
            <Button variant="subtle" onClick={() => { setPhase('empty'); setQuestions([]); setFile(null); }}>Start over</Button>
          </div>
        </Card>}

        {phase === 'error' && <Card className="center" style={{ padding: 48 }}>
          <div className="empty-state__icon" style={{ color: 'var(--error)', background: 'var(--error-soft)' }}><Icon name="alert" size={28} /></div>
          <h2 style={{ margin: '0 0 8px' }}>We couldn't finish that step</h2>
          <p className="muted" style={{ maxWidth: 520, margin: '0 auto 20px' }}>{error}</p>
          {warnings.map((warning, i) => <p key={i} className="dim tiny">{warning}</p>)}
          <div className="row" style={{ justifyContent: 'center' }}>
            <Button variant="primary" onClick={() => setPhase(file ? 'empty' : 'empty')}>Try another file</Button>
            {docId && questions.length > 0 && <Button onClick={() => void generate()}>Retry draft generation</Button>}
          </div>
        </Card>}

        {phase === 'ready' && <Card className="center">
          <Icon name="check" size={36} />
          <h2 style={{ margin: '12px 0 8px' }}>Your drafts are ready</h2>
          <Button variant="primary" onClick={() => docId && navigate(`/app/study/${docId}`)}>Open the answer editor</Button>
        </Card>}
      </motion.div>
    </AnimatePresence>
  </AppLayout>;
}

export function StudyEditor({ docId }: { docId: string }) {
  const { notify } = useApp();
  const motionApi = useMotion();
  const [doc, setDoc] = useState<DocumentRecord | null>(null);
  const [questions, setQuestions] = useState<Question[]>([]);
  const [active, setActive] = useState(0);
  const [answer, setAnswer] = useState('');
  const [dirty, setDirty] = useState(false);
  const [busy, setBusy] = useState(false);
  const [focusMode, setFocusMode] = useState(false);
  const [confirmRegenerate, setConfirmRegenerate] = useState(false);
  const [pdfUrl, setPdfUrl] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');

  const load = async () => {
    try {
      const detail = await api<{ document: DocumentRecord; questions: Question[] }>(`/api/documents/${docId}`);
      setDoc(detail.document);
      setQuestions(detail.questions);
      setAnswer(detail.questions[0]?.answer_text || '');
    } catch (err: any) { setError(err.message || 'Could not open this document'); }
    finally { setLoading(false); }
  };
  useEffect(() => { void load(); }, [docId]);

  const question = questions[active];
  const answeredCount = useMemo(() => questions.filter((q) => q.answer_text.trim()).length, [questions]);

  const select = async (index: number) => {
    if (dirty && question) await save();
    setActive(index);
    setAnswer(questions[index]?.answer_text || '');
    setDirty(false);
  };

  const save = async () => {
    if (!question) return;
    setBusy(true);
    try {
      const data = await api<{ question: Question }>(`/api/questions/${question.id}`, {
        method: 'PATCH', body: { answer_text: answer, answer_uncertain: question.answer_uncertain },
      });
      setQuestions((prev) => prev.map((q) => q.id === question.id ? data.question : q));
      setDirty(false);
      notify('Answer saved.', 'success');
    } catch (err: any) { notify(err.message || 'Save failed', 'error'); }
    finally { setBusy(false); }
  };

  const regenerate = async () => {
    if (!question) return;
    setBusy(true);
    try {
      const data = await api<{ question: Question }>(`/api/questions/${question.id}/regenerate`, { method: 'POST' });
      setQuestions((prev) => prev.map((q) => q.id === question.id ? data.question : q));
      setAnswer(data.question.answer_text);
      setDirty(true);
      notify('New draft generated — review before saving.', 'success');
    } catch (err: any) { notify(err.message || 'Regeneration failed', 'error'); }
    finally { setBusy(false); setConfirmRegenerate(false); }
  };

  const exportPdf = async () => {
    setBusy(true);
    try {
      const blob = await api<Blob>(`/api/documents/${docId}/export`, { method: 'POST', raw: true });
      if (pdfUrl) URL.revokeObjectURL(pdfUrl);
      setPdfUrl(URL.createObjectURL(blob));
    } catch (err: any) { notify(err.message || 'Export failed', 'error'); }
    finally { setBusy(false); }
  };

  if (loading) return <AppLayout title="Answer editor"><Card><Spinner label="Opening your study set…" /></Card></AppLayout>;
  if (error || !doc) return <AppLayout title="Answer editor"><Card><EmptyState icon="alert" title="Document unavailable" message={error || 'This document could not be found.'}
    action={<Button variant="primary" onClick={() => navigate('/app/library')}>Back to my documents</Button>} /></Card></AppLayout>;
  if (!questions.length) return <AppLayout title="Answer editor"><Card><EmptyState title="No questions yet" message="Extract questions from this paper before opening the editor."
    action={<Button variant="primary" onClick={() => navigate('/app/study')}>Go to study</Button>} /></Card></AppLayout>;

  return <AppLayout title={doc.title} subtitle={`${doc.subject} · ${questions.length} questions`}
    actions={<>
      <Button size="sm" variant={focusMode ? 'primary' : 'subtle'} onClick={() => setFocusMode((v) => !v)}>
        <Icon name="eye" size={16} /> {focusMode ? 'Exit focus' : 'Focus mode'}
      </Button>
      <Button size="sm" onClick={() => void exportPdf()} disabled={busy}><Icon name="download" size={16} /> Export PDF</Button>
    </>}>
    <PageHead title="Answer editor" subtitle="Write your final answers. Draft outlines are always marked for review." />
    <div className="editor-layout">
      {!focusMode && <Card tight className="editor-rail">
        <div className="editor-rail__title">Questions</div>
        <div className="editor-rail__grid">
          {questions.map((q, i) => <button key={q.id}
            className={`editor-rail__btn ${i === active ? 'editor-rail__btn--active' : ''} ${q.answer_text.trim() ? 'editor-rail__btn--done' : ''}`}
            onClick={() => void select(i)} aria-label={`Question ${q.position}`}>{q.position}</button>)}
        </div>
        <div className="glass-progress" style={{ marginTop: 16 }}><div className="glass-progress__fill" style={{ width: `${(answeredCount / questions.length) * 100}%` }} /></div>
        <p className="dim tiny center" style={{ marginTop: 8 }}>{answeredCount}/{questions.length} answered</p>
        <Button variant="subtle" block size="sm" onClick={() => navigate('/app/library')} style={{ marginTop: 12 }}>All documents</Button>
      </Card>}

      <div className="stack">
        <motion.div key={question.id} variants={motionApi.item} initial="initial" animate="animate">
          <Card className={`glass-answer-card ${question.answer_uncertain ? 'glass-answer-card--flagged' : ''}`}>
            <div className="glass-answer-card__head">
              <div>
                <div className="row" style={{ marginBottom: 8 }}>
                  <Badge>Question {question.position}</Badge>
                  <Badge tone="muted">{qtypeLabel[question.qtype] || question.qtype}</Badge>
                  <Badge tone="accent">{question.marks} marks</Badge>
                  {!question.readable && <Badge tone="error" dot>Unreadable — verify text</Badge>}
                </div>
                <h2 style={{ margin: 0, fontSize: '1.08rem', lineHeight: 1.5 }}>{question.text}</h2>
              </div>
              <div className="row no-print">
                <Button size="sm" variant="subtle" icon onClick={() => void select(Math.max(0, active - 1))} aria-label="Previous question" disabled={active === 0}><Icon name="chevron" size={16} style={{ transform: 'rotate(180deg)' }} /></Button>
                <Button size="sm" variant="subtle" icon onClick={() => void select(Math.min(questions.length - 1, active + 1))} aria-label="Next question" disabled={active === questions.length - 1}><Icon name="chevron" size={16} /></Button>
              </div>
            </div>

            {question.answer_uncertain && <div className="announcement" style={{ fontSize: '0.8rem' }}>
              <Icon name="alert" size={15} /> Draft outline — verify every point against your course material before using it.
            </div>}

            <Textarea className="editor-textarea" value={answer} onChange={(e) => { setAnswer(e.target.value); setDirty(true); }}
              aria-label={`Answer for question ${question.position}`} placeholder="Write your answer here…" />
            <div className="editor-toolbar no-print">
              <Button variant="primary" onClick={() => void save()} disabled={busy || !dirty}>
                <Icon name="check" size={16} /> {dirty ? 'Save answer' : 'Saved'}
              </Button>
              <Button variant="subtle" onClick={() => setConfirmRegenerate(true)} disabled={busy}><Icon name="refresh" size={16} /> Regenerate</Button>
              <Button variant="subtle" onClick={() => {
                void navigator.clipboard?.writeText(answer).then(() => notify('Answer copied.', 'success')).catch(() => notify('Clipboard unavailable', 'error'));
              }}><Icon name="copy" size={16} /> Copy</Button>
              <span className="spacer" />
              <span className="dim tiny">{dirty ? 'Unsaved changes' : `Last saved ${new Date(question.updated_at).toLocaleTimeString('en-IN', { hour: '2-digit', minute: '2-digit' })}`}</span>
            </div>
          </Card>
        </motion.div>
        <div className="row no-print">
          <Button variant="subtle" onClick={() => void exportPdf()}><Icon name="eye" size={16} /> Preview PDF</Button>
          <span className="dim tiny">Exports include all questions, your answers and a contents page.</span>
        </div>
      </div>
    </div>

    <ConfirmDialog open={confirmRegenerate} onClose={() => setConfirmRegenerate(false)} onConfirm={regenerate}
      title="Regenerate this draft?" message="This replaces the current draft outline for this question. Your own saved answer text will be overwritten."
      confirmLabel="Regenerate draft" />

    <Modal open={!!pdfUrl} onClose={() => setPdfUrl(null)} title="PDF preview"
      actions={<>
        <Button variant="subtle" onClick={() => setPdfUrl(null)}>Close</Button>
        {pdfUrl && <Button variant="primary" onClick={() => {
          fetch(pdfUrl).then((r) => r.blob()).then((b) => downloadBlob(b, `${doc.title.replace(/\s+/g, '_')}_revision.pdf`));
        }}><Icon name="download" size={16} /> Download</Button>}
      </>}>
      {pdfUrl && <iframe className="pdf-frame" src={pdfUrl} title="Revision PDF preview" />}
    </Modal>
  </AppLayout>;
}
