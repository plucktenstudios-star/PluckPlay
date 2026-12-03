import { createService } from './service.ts';

const keys = JSON.parse(Deno.env.get('SUPABASE_PUBLISHABLE_KEYS') ?? '{}') as Record<string, string>;
const serviceKeys = JSON.parse(Deno.env.get('SUPABASE_SECRET_KEYS') ?? '{}') as Record<string, string>;

Deno.serve(createService({
  origin: Deno.env.get('SUPABASE_URL') ?? '',
  serviceKey: serviceKeys.default || Deno.env.get('SUPABASE_SERVICE_ROLE_KEY') || '',
  keys: [...Object.values(keys), Deno.env.get('SUPABASE_ANON_KEY') ?? ''].filter(Boolean),
  tmdb: () => Deno.env.get('TMDB_READ_ACCESS_TOKEN') ?? '',
}));
