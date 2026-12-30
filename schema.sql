-- Run this in Supabase SQL Editor.
-- Creates tables and enables RLS with NO public policies.
-- Only the service role key (used by Flask backend) can access data.

create extension if not exists "pgcrypto";

create table if not exists public.users (
    id uuid primary key default gen_random_uuid(),
    name text not null,
    roll_no text not null unique,
    email text not null unique,
    password_hash text not null,
    is_admin boolean not null default false,
    created_at timestamptz not null default now()
);

create table if not exists public.items (
    id uuid primary key default gen_random_uuid(),
    user_id uuid not null references public.users(id) on delete cascade,
    type text not null check (type in ('lost', 'found')),
    title text not null,
    category text not null check (category in ('Electronics', 'ID Cards', 'Books', 'Keys', 'Bags', 'Clothing', 'Other')),
    location text not null check (location in ('Classroom', 'Lab', 'Library', 'Cafeteria', 'Parking', 'Ground', 'Other')),
    date_lost_found date not null,
    description text not null,
    photo_path text not null,
    status text not null default 'Open' check (status in ('Open', 'Returned')),
    created_at timestamptz not null default now()
);

create table if not exists public.claims (
    id uuid primary key default gen_random_uuid(),
    item_id uuid not null references public.items(id) on delete cascade,
    claimant_user_id uuid not null references public.users(id) on delete cascade,
    proof_text text not null,
    status text not null default 'Pending' check (status in ('Pending', 'Approved', 'Rejected')),
    created_at timestamptz not null default now(),
    reviewed_at timestamptz null
);

create index if not exists idx_items_user_id on public.items(user_id);
create index if not exists idx_items_status on public.items(status);
create index if not exists idx_claims_item_id on public.claims(item_id);
create unique index if not exists idx_claims_unique_claimant on public.claims(item_id, claimant_user_id);
create index if not exists idx_claims_claimant_user_id on public.claims(claimant_user_id);

-- Enable Row Level Security on all tables.
alter table public.users enable row level security;
alter table public.items enable row level security;
alter table public.claims enable row level security;

-- No policies are created on purpose.
-- This blocks anon/authenticated public access.
-- Flask uses the Supabase service role key on the server only.

-- After registering a normal account, make it admin by running:
-- update public.users set is_admin = true where email = 'your-admin-email@example.com';

-- Storage (manual step in Supabase Dashboard):
-- 1. Create a PRIVATE bucket named: item-photos
-- 2. Do not make it public. Flask will generate short-lived signed URLs.
