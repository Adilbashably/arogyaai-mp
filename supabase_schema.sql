-- Arogya AI - Elderly Care Portal: Supabase PostgreSQL Schema
-- Run this SQL in your Supabase SQL Editor to create or update the schema.

create table if not exists app_users (
  id text primary key,
  username text unique not null,
  password text not null,
  role text not null check (role in ('patient', 'doctor', 'admin')),
  full_name text not null,
  phone text,
  language text default 'en',
  font_scale text default 'large',
  assigned_doctor_id text,
  age integer,
  gender text default '',
  blood_group text,
  medical_conditions text,
  is_active boolean default true,
  created_at timestamptz default now()
);

alter table app_users
  add column if not exists gender text default '';

create table if not exists patient_doctors (
  id bigserial primary key,
  patient_id text not null references app_users(id) on delete cascade,
  doctor_id text not null references app_users(id) on delete cascade,
  is_primary boolean default false,
  created_at timestamptz default now(),
  unique(patient_id, doctor_id)
);

create table if not exists feeling_checkins (
  id bigserial primary key,
  patient_id text not null references app_users(id) on delete cascade,
  feeling_code text not null,
  feeling_label text not null,
  note text default '',
  created_at timestamptz not null default now(),
  locked_until timestamptz not null
);

create table if not exists health_metrics (
  id bigserial primary key,
  patient_id text not null references app_users(id) on delete cascade,
  bp_systolic integer not null,
  bp_diastolic integer not null,
  blood_sugar integer,
  heart_rate integer,
  notes text default '',
  recorded_by text default '',
  recorded_at timestamptz not null default now()
);

create table if not exists appointments (
  id bigserial primary key,
  patient_id text not null references app_users(id) on delete cascade,
  doctor_id text not null references app_users(id) on delete cascade,
  scheduled_for text not null,
  reason text not null,
  status text not null default 'Requested',
  created_by_role text default 'patient',
  doctor_note text default '',
  created_at timestamptz not null default now()
);

create table if not exists doctor_messages (
  id bigserial primary key,
  patient_id text not null references app_users(id) on delete cascade,
  doctor_id text not null references app_users(id) on delete cascade,
  sender_id text not null,
  sender_role text not null check (sender_role in ('patient', 'doctor')),
  sender_name text not null,
  message_text text not null,
  via_voice boolean default false,
  created_at timestamptz not null default now()
);

create table if not exists doctor_peer_messages (
  id bigserial primary key,
  sender_doctor_id text not null references app_users(id) on delete cascade,
  receiver_doctor_id text not null references app_users(id) on delete cascade,
  sender_name text not null,
  patient_ref text default '',
  message_text text not null,
  via_voice boolean default false,
  created_at timestamptz not null default now()
);

create table if not exists chatbot_messages (
  id bigserial primary key,
  patient_id text not null references app_users(id) on delete cascade,
  sender text not null check (sender in ('patient', 'doctor', 'admin', 'bot')),
  message_text text not null,
  language text default 'en',
  created_at timestamptz not null default now()
);

alter table chatbot_messages
  drop constraint if exists chatbot_messages_sender_check;
alter table chatbot_messages
  add constraint chatbot_messages_sender_check
  check (sender in ('patient', 'doctor', 'admin', 'bot'));

create table if not exists prescriptions (
  id bigserial primary key,
  patient_id text not null references app_users(id) on delete cascade,
  title text not null,
  raw_ocr_text text not null,
  simplified_summary text not null,
  medicines_json text not null,
  image_name text default '',
  prescribed_by text default '',
  created_at timestamptz not null default now()
);

create table if not exists food_facilities (
  id bigserial primary key,
  name text not null,
  hospital_nearby text not null,
  address text not null,
  city text not null,
  distance_km text not null,
  timings text not null,
  meal_cost text not null,
  meal_details text not null,
  contact_phone text not null,
  maps_query text default ''
);

create table if not exists emergency_alerts (
  id bigserial primary key,
  patient_id text not null references app_users(id) on delete cascade,
  patient_name text not null,
  doctor_id text not null,
  doctor_name text not null,
  emergency_number text not null default '108',
  location_note text default 'Registered Home / Portal SOS',
  status text not null default 'Active',
  acknowledged_by text default '',
  created_at timestamptz not null default now()
);
