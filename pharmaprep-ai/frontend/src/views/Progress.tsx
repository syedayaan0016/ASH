import React, { useEffect, useState } from 'react';
import { motion } from 'motion/react';
import { Badge, Card, ChartCard, Icon, Progress as Bar, Spinner } from '../components/Glass';
import { AppLayout, PageHead } from '../components/Layout';
import { BarChart } from '../components/Charts';
import { api } from '../lib/api';
import { useMotion } from '../lib/motion';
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

export function Progress() {
  const motionApi = useMotion();
  const [data, setData] = useState<ProgressData | null>(null);
  const [docs, setDocs] = useState<DocumentRecord[]>([]);
  useEffect(() => {
    void apiGet();
  }, []);

  const apiGet = async () => {
    try {
      const progress = await api<ProgressData>('/api/progress');
      const documents = await api<{ documents: DocumentRecord[] }>('/api/documents');
      setData(progress); setDocs(documents.documents);
    } catch { /* keep empty state */ }
  };

  const totalDocs = docs.length;
  const earned = data?.achievements.filter((a) => a.earned).length || 0;

  return <AppLayout title="Progress" subtitle="Your study journey, built from real activity">
    <PageHead title="Your progress" subtitle="Every streak, milestone and mastery indicator comes from work you actually did." />
    {!data ? <Card><Spinner label="Loading your progress…" /></Card> : <motion.div variants={motionApi.list} initial="initial" animate="animate" className="stack">
      <motion.div variants={motionApi.item} className="grid grid--2" style={{ gridTemplateColumns: 'minmax(0, 1fr) minmax(0, 1.6fr)' }}>
        <Card className="center">
          <h3 style={{ margin: '0 0 20px', fontSize: '0.95rem' }}>Study streak</h3>
          <div className="streak-ring" style={{ width: 130, height: 130, margin: '0 auto', ['--pct' as any]: Math.min(100, data.streak / 14 * 100) }}>
            <div><strong>{data.streak}</strong><span>DAYS</span></div>
          </div>
          <p className="muted" style={{ fontSize: '0.84rem', margin: '18px 0 0' }}>
            {data.streak ? 'Consistency is paying off. Keep it gentle and steady.' : 'Start today — one question paper is enough.'}
          </p>
          <div className="announcement" style={{ marginTop: 18, marginBottom: 0, textAlign: 'left' }}>
            <Icon name="check" size={15} /> Missing a day never resets anything into a penalty. Streaks simply count consecutive active days.
          </div>
        </Card>
        <ChartCard title="Activity this week" action={<Badge tone="muted">{data.week.reduce((sum, d) => sum + d.activities, 0)} sessions</Badge>}>
          <BarChart data={data.week.map((d) => ({ label: new Date(d.date + 'T00:00:00').toLocaleDateString('en-IN', { weekday: 'short' }).slice(0, 3), value: d.activities }))} />
        </ChartCard>
      </motion.div>

      <motion.div variants={motionApi.item} className="grid grid--3">
        <Card><div className="glass-stat-card__label">Questions extracted</div><div className="glass-stat-card__value mono">{data.total_questions}</div><div className="dim tiny">{totalDocs} document{totalDocs === 1 ? '' : 's'}</div></Card>
        <Card><div className="glass-stat-card__label">Answers written</div><div className="glass-stat-card__value mono">{data.completed_answers}</div><div className="dim tiny">Saved in your editor</div></Card>
        <Card><div className="glass-stat-card__label">Completion</div><div className="glass-stat-card__value mono">{data.completion}%</div><Bar value={data.completion} tone="success" /></Card>
      </motion.div>

      <motion.div variants={motionApi.item} className="grid grid--2">
        <Card>
          <div className="section-head" style={{ marginTop: 0 }}><h2>Achievements</h2><Badge tone="success">{earned} earned</Badge></div>
          <div className="question-list">
            {data.achievements.map((achievement) => <div key={achievement.id} className="question-row" style={{ opacity: achievement.earned ? 1 : 0.55 }}>
              <span className="question-row__num" style={{ background: achievement.earned ? 'var(--success-soft)' : undefined, color: achievement.earned ? 'var(--success)' : undefined }}>
                <Icon name={achievement.earned ? 'trophy' : 'lock'} size={14} />
              </span>
              <span className="question-row__text">{achievement.title}</span>
              <Badge tone={achievement.earned ? 'success' : 'muted'}>{achievement.earned ? 'Earned' : 'Locked'}</Badge>
            </div>)}
          </div>
          <p className="dim tiny" style={{ marginBottom: 0, marginTop: 14 }}>Achievements are only awarded from tracked activity — never invented.</p>
        </Card>
        <Card>
          <div className="section-head" style={{ marginTop: 0 }}><h2>Subject mastery</h2></div>
          {data.subjects.length === 0 ? <p className="muted tiny">Upload a paper to start building subject mastery.</p> : data.subjects.map((subject) => <div key={subject.subject} style={{ marginBottom: 18 }}>
            <div className="row" style={{ justifyContent: 'space-between' }}>
              <strong style={{ fontSize: '0.88rem' }}>{subject.subject}</strong>
              <span className="dim tiny">{subject.questions} questions · {subject.documents} docs</span>
            </div>
            <Bar value={subject.mastery} tone="success" label="Mastery indicator" />
          </div>)}
        </Card>
      </motion.div>
    </motion.div>}
  </AppLayout>;
}
