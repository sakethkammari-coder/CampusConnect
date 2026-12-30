-- Run once in the Supabase SQL Editor. Keeps the existing events and registrations tables.
-- Existing table keys verified: events(id,title,capacity,organizer_id,status),
-- registrations(id,event_id,user_id,created_at).
alter table public.events
  add column if not exists category text,
  add column if not exists date date,
  add column if not exists start_time time,
  add column if not exists venue text,
  add column if not exists description text,
  add column if not exists organizer_name text;

alter table public.registrations
  add column if not exists student_name text,
  add column if not exists student_email text,
  add column if not exists student_id text,
  add column if not exists department text;

-- Organizer profiles in this app are local demo profiles, not Supabase Auth users.
-- This allows the publishable-key API to create event rows. Anyone with the public
-- app can publish an event until organizer authentication is added.
drop policy if exists "CampusConnect public event inserts" on public.events;
create policy "CampusConnect public event inserts"
  on public.events
  for insert
  to anon, authenticated
  with check (true);

-- The event row lock makes duplicate and capacity checks atomic across API workers.
create or replace function public.register_for_event(p_payload jsonb)
returns jsonb
language plpgsql
set search_path = ''
as $$
declare
  event_key text;
  student_key text;
  event_record jsonb;
  capacity_value integer;
  registrations_count bigint;
  insert_columns text;
  insert_values text;
  inserted_record jsonb;
begin
  event_key := p_payload ->> 'event_id';
  student_key := p_payload ->> 'user_id';
  if event_key is null or student_key is null then
    return jsonb_build_object('ok', false, 'error', 'event_id and user_id are required');
  end if;

  select to_jsonb(e) into event_record
  from public.events as e
  where e.id::text = event_key
  for update;
  if event_record is null then
    return jsonb_build_object('ok', false, 'error', 'Event not found');
  end if;

  if coalesce((event_record ->> 'is_closed')::boolean, false)
     or lower(coalesce(event_record ->> 'status', '')) in ('closed', 'cancelled') then
    return jsonb_build_object('ok', false, 'error', 'Registration is closed for this event');
  end if;

  if exists (
    select 1 from public.registrations as r
    where r.event_id::text = event_key and r.user_id::text = student_key
  ) then
    return jsonb_build_object('ok', false, 'error', 'You are already registered for this event');
  end if;

  select (event_record ->> 'capacity')::integer into capacity_value;
  if capacity_value is not null then
    select count(*) into registrations_count
    from public.registrations as r where r.event_id::text = event_key;
    if registrations_count >= capacity_value then
      return jsonb_build_object('ok', false, 'error', 'This event is full');
    end if;
  end if;

  select string_agg(format('%I', key), ', '),
         string_agg(format('(r).%I', key), ', ')
    into insert_columns, insert_values
  from jsonb_object_keys(p_payload) as fields(key);
  if insert_columns is null then
    return jsonb_build_object('ok', false, 'error', 'A registration payload is required');
  end if;

  execute format(
    'insert into public.registrations as inserted (%s) select %s from jsonb_populate_record(null::public.registrations, $1) as r returning to_jsonb(inserted)',
    insert_columns, insert_values
  ) using p_payload into inserted_record;
  return jsonb_build_object('ok', true, 'registration', inserted_record);
end;
$$;

revoke all on function public.register_for_event(jsonb) from public;
grant execute on function public.register_for_event(jsonb) to anon, authenticated;

notify pgrst, 'reload schema';
