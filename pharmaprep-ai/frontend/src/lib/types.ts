export interface User {
  id: string;
  email: string;
  full_name: string;
  student_id?: string | null;
  role: 'student' | 'support_admin' | 'admin' | 'super_admin';
  is_active: boolean;
  admin_notes?: string;
  created_at: string;
}

export interface Subscription {
  id?: string;
  plan_type?: 'paid' | 'free' | 'promo' | 'lifetime';
  source?: string;
  reason?: string;
  starts_at?: string;
  expires_at?: string | null;
  lifetime?: boolean;
  days_remaining?: number | null;
  expiring_soon?: boolean;
}

export interface PublicConfig {
  product_name: string;
  price_paise: number;
  currency: string;
  duration_days: number;
  paid_enabled: boolean;
  registration_enabled: boolean;
  maintenance_mode: boolean;
  payment_provider: string;
  upload_limit_mb: number;
  daily_processing_limit: number;
  support_email: string;
  terms_url: string;
  privacy_url: string;
  brand_accent: string;
}

export interface Question {
  id: string;
  position: number;
  text: string;
  qtype: string;
  marks: number;
  readable: boolean;
  confidence: number;
  answer_text: string;
  answer_uncertain: boolean;
  updated_at: string;
}

export interface DocumentRecord {
  id: string;
  title: string;
  subject: string;
  filename: string;
  size_bytes: number;
  status: string;
  question_count: number;
  created_at: string;
  updated_at: string;
}

export interface Toast {
  id: string;
  message: string;
  kind: 'success' | 'error' | 'info';
}
