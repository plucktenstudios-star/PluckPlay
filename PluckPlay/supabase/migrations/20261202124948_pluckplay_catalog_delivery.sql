insert into storage.buckets (id, name, public, file_size_limit, allowed_mime_types)
values ('pluckplay-library', 'pluckplay-library', false, 33554432, array['application/gzip', 'application/json']);

create table public.pluckplay_metadata (
    key text not null check (key ~ '^[a-f0-9]{40}$'),
    mode smallint not null check (mode in (0, 1)),
    payload jsonb not null check (jsonb_typeof(payload) = 'object'),
    valid_until timestamptz not null,
    primary key (key, mode)
);

alter table public.pluckplay_metadata enable row level security;
revoke all on public.pluckplay_metadata from public, anon, authenticated;
grant select, insert, update on public.pluckplay_metadata to service_role;
