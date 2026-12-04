create table if not exists public.pluckplay_config (
    key text primary key,
    value text not null,
    updated_at timestamptz not null default now()
);

alter table public.pluckplay_config enable row level security;

revoke all on public.pluckplay_config from public, anon, authenticated;
grant select on public.pluckplay_config to authenticated, service_role;

create policy pluckplay_config_read_auth
    on public.pluckplay_config
    for select
    to authenticated
    using (true);
