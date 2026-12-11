import React, { useEffect, useState } from 'react';
import { motion } from 'motion/react';
import { Badge, Button, Card, ChartCard, EmptyState, Icon, Progress, Skeleton, StatCard } from '../components/Glass';
import { AppLayout, navigate, PageHead } from '../components/Layout';
import { api } from '../lib/api';
import { useMotion } from '../lib/motion';
import { useApp } from '../lib/store';
import type { DocumentRecord } from '../lib/types';

interface ProgressData {
  streak: number;
  week: { date: string; activities: number }[];
  total_questions: number;
  completed_answers: number;
  completion: number;
  subjects: { subject: string; questions: number; documents: number; mastery: number }[];
  achievements: { id: string; title: string; earned: boolean }[];
}

export function Dashboard() {
  const { user, subscription, config } = useApp();
  const motionApi = useMotion();
  const [documents, setDocuments] = useState<DocumentRecord[] | null>(null);
  const [progress, setProgress] = useState<ProgressData | null>(null);
  const [announcement, setAnnouncement] = useState<string>('');

  useEffect(() => {
    void api<{ documents: DocumentRecord[] }>('/api/documents').then((d) => setDocuments(d.documents)).catch(() => setDocuments([]));
    void api<ProgressData>('/api/progress').then(setProgress).catch(() => setProgress(null));
    void api<{ announcements: { title: string; body: string }[] }>('/api/admin/announcements')
      .then((d) => setAnnouncement(d.announcements[0]?.body || '')).catch(() => {});
  }, []);

  const hour = new Date().getHours();
  const greeting = hour < 12 ? 'Good morning' : hour < 17 ? 'Good afternoon' : 'Good evening';
  const firstName = user?.full_name?.split(' ')[0] || 'student';
  const recent = documents?.slice(0, 3) || [];
  const continueDoc = documents?.find((d) => d.status === 'ready') || null;

  return <AppLayout title="Dashboard" subtitle="Your study space">
    {announcement && <div className="announcement" role="status"><Icon name="bell" size={17} />{announcement}</div>}
    <PageHead title={`${greeting}, ${firstName}`} subtitle="Pick up where you left off, or turn a new question paper into revision notes."
      action={<Button variant="primary" onClick={() => navigate('/app/study')}><Icon name="plus" size={17} /> New study set</Button>} />

    <motion.div variants={motionApi.list} initial="initial" animate="animate" className="stack">
      <motion.div variants={motionApi.item}>
        <section className="hero">
          <div className="hero__glow" />
          <Badge tone="success" dot>Ready when you are</Badge>
          <h2>Study smarter,<br />not longer.</h2>
          <p>Upload a question paper and get a structured, editable answer draft for every question — in the order your lecturer wrote them.</p>
          <div className="hero__actions">
            <Button variant="primary" size="lg" onClick={() => navigate('/app/study')}><Icon name="upload" size={18} /> Upload question paper</Button>
            {continueDoc && <Button size="lg" onClick={() => navigate(`/app/study/${continueDoc.id}`)}><Icon name="edit" size={17} /> Continue studying</Button>}
          </div>
        </section>
      </motion.div>

      <motion.div variants={motionApi.item} className="grid grid--4">
        {!progress ? Array.from({ length: 4 }).map((_, i) => <Card key={i} tight><Skeleton height={18} width="60%" /><Skeleton height={34} width="45%" /></Card>) : <>
          <StatCard label="Study streak" value={`${progress.streak} days`} foot="Keep going — no penalty for breaks" icon="trophy" />
          <StatCard label="Questions extracted" value={progress.total_questions} foot="Across all documents" icon="file" />
          <StatCard label="Answers written" value={progress.completed_answers} foot="Saved in your editor" icon="edit" tone="success" />
          <StatCard label="Completion" value={`${progress.completion}%`} foot="Answers completed" icon="target" />
        </>}
      </motion.div>

      <motion.div variants={motionApi.item} className="grid grid--2" style={{ gridTemplateColumns: 'minmax(0, 1.6fr) minmax(0, 1fr)' }}>
        <Card>
          <div className="section-head" style={{ marginTop: 0 }}><h2>Continue studying</h2>
            <button onClick={() => navigate('/app/library')}>View all <Icon name="chevron" size={14} /></button></div>
          {continueDoc ? <div className="glass-doc-card" style={{ border: 0, background: 'rgba(255,255,255,0.035)', padding: 16 }}
            onClick={() => navigate(`/app/study/${continueDoc.id}`)} role="button" tabIndex={0}
            onKeyDown={(e) => e.key === 'Enter' && navigate(`/app/study/${continueDoc.id}`)}>
            <div className="glass-doc-card__row">
              <div className="glass-doc-card__icon"><Icon name="file" size={20} /></div>
              <div style={{ flex: 1, minWidth: 0 }}>
                <strong style={{ display: 'block', overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>{continueDoc.title}</strong>
                <span className="glass-doc-card__meta">{continueDoc.subject} · {continueDoc.question_count} questions</span>
              </div>
              <Icon name="chevron" size={18} />
            </div>
            <Progress value={progress ? progress.completion : 0} label="Answer progress" />
          </div> : <EmptyState icon="bookOpen" title="No study sets yet" message="Upload your first question paper to begin."
            action={<Button variant="primary" onClick={() => navigate('/app/study')}>Upload a paper</Button>} />}
          {recent.length > 1 && <div className="section-head"><h2>Recent documents</h2></div>}
          {recent.filter((d) => d.id !== continueDoc?.id).map((doc) => (
            <button key={doc.id} className="question-row" onClick={() => navigate(`/app/study/${doc.id}`)}>
              <span className="question-row__num"><Icon name="file" size={14} /></span>
              <span className="question-row__text"><strong>{doc.title}</strong><br /><span className="dim tiny">{doc.subject} · {doc.question_count} questions</span></span>
              <Icon name="chevron" size={16} />
            </button>
          ))}
        </Card>

        <div className="stack">
          <Card>
            <div className="section-head" style={{ marginTop: 0 }}><h2>This week</h2><span className="glass-badge glass-badge--muted tiny">{progress?.streak || 0} day streak</span></div>
            <div className="row" style={{ justifyContent: 'space-between', alignItems: 'flex-end', height: 110 }}>
              {(progress?.week || Array.from({ length: 7 }, (_, i) => ({ date: '', activities: 0 }))).map((day, i) => (
                <div key={day.date || i} className="center" style={{ flex: 1 }}>
                  <div style={{ width: 26, height: Math.max(6, (day.activities || 0) * 18 + 6), margin: '0 auto 6px', borderRadius: 8, background: day.activities ? 'linear-gradient(180deg,var(--accent-2),var(--accent))' : 'rgba(255,255,255,0.08)' }} />
                  <span className="dim" style={{ fontSize: '0.62rem' }}>{day.date ? new Date(day.date + 'T00:00:00').toLocaleDateString('en-IN', { weekday: 'short' }).slice(0, 2) : '–'}</span>
                </div>
              ))}
            </div>
            <button className="glass-button glass-button--subtle glass-button--sm" onClick={() => navigate('/app/progress')}>See full progress <Icon name="chevron" size={14} /></button>
          </Card>

          <Card>
            <div className="section-head" style={{ marginTop: 0 }}><h2>Subscription</h2></div>
            <div className="row" style={{ justifyContent: 'space-between' }}>
              <div>
                <Badge tone={subscription ? (subscription.plan_type === 'paid' ? 'success' : 'accent') : 'muted'} dot>
                  {subscription ? subscription.plan_type.toUpperCase() : 'NO ACTIVE PLAN'}
                </Badge>
                <p className="muted tiny" style={{ margin: '10px 0 0' }}>
                  {subscription ? (subscription.lifetime ? 'Lifetime access' : `${subscription.days_remaining} days remaining`) : 'Free access is available through your admin.'}
                </p>
              </div>
              <Icon name="card" size={26} />
            </div>
            <Button variant="subtle" block size="sm" style={{ marginTop: 12 }} onClick={() => navigate('/app/subscription')}>
              Manage subscription <Icon name="chevron" size={14} />
            </Button>
          </Card>
        </div>
      </motion.div>

      {progress && progress.subjects.length > 0 && <motion.div variants={motionApi.item}>
        <ChartCard title="Subject collection" action={<button onClick={() => navigate('/app/library')}>Browse all</button>}>
          <div className="grid grid--3">
            {progress.subjects.slice(0, 6).map((subject) => <div key={subject.subject} className="subject-chip">
              <div className="subject-chip__icon"><Icon name="bookOpen" size={17} /></div>
              <div style={{ flex: 1, minWidth: 0 }}>
                <div style={{ fontSize: '0.85rem', fontWeight: 600, overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>{subject.subject}</div>
                <div className="dim tiny">{subject.questions} questions · {subject.documents} docs</div>
                <Progress value={subject.mastery} tone="success" />
              </div>
            </div>)}
          </div>
        </ChartCard>
      </motion.div>}
    </motion.div>
  </AppLayout>;
}
