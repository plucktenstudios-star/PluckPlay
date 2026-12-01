import json
import re
from urllib.parse import urlsplit

import tmdb
from classification import words


IMAGE_SIZES = ('w185', 'w342', 'w500', 'w780', 'w1280')
EPISODE = re.compile(r'\bS(\d{1,2})[\s._-]*E(\d{1,3})\b', re.I)
TRAILER = re.compile(r'[A-Za-z0-9_-]{11}')
MAX_DETAIL_BYTES = 40_000


def image_url(path, size='w342'):
    if isinstance(path, str) and tmdb.POSTER_PATH.fullmatch(path) and size in IMAGE_SIZES:
        return f'https://{tmdb.IMAGE_HOST}/t/p/{size}{path}'
    return ''


def image_reference(value):
    if not isinstance(value, str):
        return ''
    try:
        url = urlsplit(value)
    except ValueError:
        return ''
    if url.scheme == 'https' and url.netloc == tmdb.IMAGE_HOST and not (url.query or url.fragment):
        prefix, _, path = url.path.removeprefix('/t/p/').partition('/')
        return image_url('/' + path, prefix) if url.path.startswith('/t/p/') else ''
    return ''


def clean(value, limit=180):
    return value.strip()[:limit] if isinstance(value, str) else ''


def number(value):
    return value if type(value) in (int, float) and 0 <= value < 10**13 else 0


def records(items, limit=40):
    return [item for item in items[:limit] if isinstance(item, dict)] if isinstance(items, list) else []


def names(items, field='name', limit=25):
    return list(dict.fromkeys(name for row in records(items, limit) if (name := clean(row.get(field)))))


def identity(name, kind):
    kind = 'tv' if kind == 'Séries' else 'movie'
    episode = EPISODE.search(name) if kind == 'tv' else None
    if episode:
        name = name[:episode.start()].rstrip(' -:._|')
    title, year, alternate = tmdb.movie_query(name)
    return kind, title, year, alternate


def fetch(client, name, kind):
    media, title, year, alternate = identity(name, kind)
    if not words(title).strip():
        return {}
    match = tmdb.match_title(client.search_results(title, year, media), title, year, media)
    if not match and alternate:
        match = tmdb.match_title(client.search_results(alternate, '', media), alternate, '', media)
    if not match:
        return {}
    extras = 'credits,videos,images,external_ids,' + ('release_dates' if media == 'movie' else 'content_ratings')
    endpoint = f'/{media}/{match["id"]}'
    try:
        try:
            data = client.request(endpoint, language='pt-BR', append_to_response=extras,
                                  include_image_language='pt,en,null', max_bytes=6 * 1024 * 1024)
        except tmdb.ResponseTooLarge:
            data = client.request(endpoint, language='pt-BR', append_to_response=extras.replace(',images', ''),
                                  max_bytes=6 * 1024 * 1024)
    except tmdb.TmdbError as error:
        if error.status == 404:
            return {}
        raise
    return from_tmdb(data, media)


def from_tmdb(data, media):
    def section(key):
        value = data.get(key)
        return value if isinstance(value, dict) else {}

    movie = media == 'movie'
    credits = section('credits')
    crew = records(credits.get('crew'), 300)
    ratings = records(section('release_dates' if movie else 'content_ratings').get('results'), 120)
    certificate = ''
    for country in ('BR', 'US'):
        for row in ratings:
            if row.get('iso_3166_1') != country:
                continue
            options = records(row.get('release_dates')) if movie else [row]
            field = 'certification' if movie else 'rating'
            certificate = next((clean(option.get(field), 16) for option in options if clean(option.get(field), 16)), '')
            if certificate:
                break
        if certificate:
            break
    videos = []
    for video in records(section('videos').get('results'), 70):
        key = video.get('key')
        if video.get('site') == 'YouTube' and video.get('type') in ('Trailer', 'Teaser') and isinstance(key, str) and TRAILER.fullmatch(key):
            videos.append({'key': key, 'name': clean(video.get('name')), 'type': video['type']})
    videos.sort(key=lambda value: value['type'] != 'Trailer')
    gallery = []
    for category, size in (('backdrops', 'w780'), ('posters', 'w342'), ('logos', 'w342')):
        gallery += [url for row in records(section('images').get(category), 6)
                    if (url := image_url(row.get('file_path'), size))]
    runtimes = data.get('episode_run_time')
    runtime = data.get('runtime') if movie else (runtimes[0] if isinstance(runtimes, list) and runtimes else 0)
    return sanitize({
        'id': data.get('id'), 'media': media,
        'title': data.get('title' if movie else 'name'),
        'original': data.get('original_title' if movie else 'original_name'),
        'tagline': data.get('tagline'), 'overview': data.get('overview'),
        'release': data.get('release_date' if movie else 'first_air_date'),
        'last_air_date': data.get('last_air_date'), 'runtime': runtime,
        'rating': data.get('vote_average'), 'votes': data.get('vote_count'),
        'status': data.get('status'), 'certificate': certificate, 'language': data.get('original_language'),
        'budget': data.get('budget'), 'revenue': data.get('revenue'), 'popularity': data.get('popularity'),
        'episodes': data.get('number_of_episodes'), 'season_count': data.get('number_of_seasons'),
        'genres': names(data.get('genres')), 'studios': names(data.get('production_companies')),
        'countries': names(data.get('production_countries')), 'languages': names(data.get('spoken_languages')),
        'networks': names(data.get('networks')), 'collection': section('belongs_to_collection').get('name'),
        'directors': names([row for row in crew if row.get('job') == 'Director']),
        'writers': names([row for row in crew if row.get('job') in ('Writer', 'Screenplay', 'Story')]),
        'creators': names(data.get('created_by')),
        'imdb': section('external_ids').get('imdb_id') or data.get('imdb_id'),
        'poster': image_url(data.get('poster_path'), 'w500'),
        'backdrop': image_url(data.get('backdrop_path'), 'w1280'),
        'cast': [{'name': row.get('name'), 'role': row.get('character'), 'photo': image_url(row.get('profile_path'), 'w185')}
                 for row in records(credits.get('cast'), 24)],
        'seasons': [{'number': row.get('season_number'), 'episodes': row.get('episode_count'), 'name': row.get('name'),
                     'air': row.get('air_date'), 'overview': row.get('overview'), 'poster': image_url(row.get('poster_path'))}
                    for row in records(data.get('seasons'), 35)],
        'videos': videos[:12], 'gallery': gallery,
    })


def sanitize(data):
    if not isinstance(data, dict) or not data or data.get('media') not in ('movie', 'tv'):
        return {}
    result = {'media': data['media']}
    for key in ('title', 'original', 'tagline', 'release', 'last_air_date', 'status', 'certificate', 'language', 'collection'):
        if value := clean(data.get(key)):
            result[key] = value
    if overview := clean(data.get('overview'), 5000):
        result['overview'] = overview
    for key in ('id', 'runtime', 'rating', 'votes', 'budget', 'revenue', 'popularity', 'episodes', 'season_count'):
        if value := number(data.get(key)):
            result[key] = value
    for key in ('genres', 'studios', 'countries', 'languages', 'networks', 'directors', 'writers', 'creators'):
        if isinstance(data.get(key), list):
            result[key] = [value for item in data[key][:25] if (value := clean(item, 100))]
    for key in ('poster', 'backdrop'):
        if reference := image_reference(data.get(key)):
            result[key] = reference
    if isinstance(data.get('gallery'), list):
        result['gallery'] = [reference for item in data['gallery'][:18] if (reference := image_reference(item))]
    imdb = clean(data.get('imdb'), 24)
    if re.fullmatch(r'tt\d{6,12}', imdb):
        result['imdb'] = imdb
    result['cast'] = [{'name': clean(row.get('name'), 110), 'role': clean(row.get('role'), 135),
                       'photo': image_reference(row.get('photo'))}
                      for row in records(data.get('cast'), 24) if clean(row.get('name'))]
    result['seasons'] = [{'number': number(row.get('number')), 'episodes': number(row.get('episodes')),
                          'name': clean(row.get('name'), 110), 'air': clean(row.get('air'), 16),
                          'overview': clean(row.get('overview'), 480), 'poster': image_reference(row.get('poster'))}
                         for row in records(data.get('seasons'), 35) if clean(row.get('name'))]
    result['videos'] = [{'key': row['key'], 'name': clean(row.get('name'), 150), 'type': clean(row.get('type'), 16)}
                        for row in records(data.get('videos'), 12)
                        if isinstance(row.get('key'), str) and TRAILER.fullmatch(row['key'])]
    if len(encode(result).encode('utf-8')) > MAX_DETAIL_BYTES:
        for season in result['seasons']:
            season['overview'] = ''
    return result


def encode(value):
    return json.dumps(value, ensure_ascii=False, separators=(',', ':')) if value else ''


def decode(value):
    return sanitize(json.loads(value)) if value else {}


def artwork(item):
    return item['logo'] or item['tmdb_poster'] or item['official_poster']
