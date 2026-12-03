create table public.pluckplay_titles (
    id text primary key check (id ~ '^[a-f0-9]{40}$'),
    kind text not null check (kind in ('film','series','live')),
    category text not null,
    search text not null,
    priority integer not null,
    card jsonb not null,
    identity jsonb
);

create table public.pluckplay_episodes (
    title_id text not null references public.pluckplay_titles(id),
    season integer not null,
    number integer not null,
    id text not null check (id ~ '^[a-f0-9]{40}$'),
    title text not null,
    primary key (title_id, season, number, id)
);

create table public.pluckplay_categories (
    kind text not null,
    name text not null,
    primary key (kind, name)
);

create index pluckplay_titles_kind_page on public.pluckplay_titles(kind, priority desc, id);
create index pluckplay_titles_category_page on public.pluckplay_titles(kind, category, priority desc, id);
create index pluckplay_titles_home_page on public.pluckplay_titles(priority desc, id);
create extension if not exists pg_trgm with schema extensions;
create index pluckplay_titles_search on public.pluckplay_titles using gin(search extensions.gin_trgm_ops);

alter table public.pluckplay_titles enable row level security;
alter table public.pluckplay_episodes enable row level security;
alter table public.pluckplay_categories enable row level security;

revoke all on public.pluckplay_titles, public.pluckplay_episodes, public.pluckplay_categories from public, anon, authenticated;
grant select on public.pluckplay_titles, public.pluckplay_episodes, public.pluckplay_categories to anon, authenticated, service_role;
create policy pluckplay_titles_read_public on public.pluckplay_titles for select to anon, authenticated using (true);
create policy pluckplay_episodes_read_public on public.pluckplay_episodes for select to anon, authenticated using (true);
create policy pluckplay_categories_read_public on public.pluckplay_categories for select to anon, authenticated using (true);

create schema pluckplay_import;
revoke all on schema pluckplay_import from public, anon, authenticated;
create unlogged table pluckplay_import.titles (like public.pluckplay_titles including defaults);
create unlogged table pluckplay_import.episodes (like public.pluckplay_episodes including defaults);
