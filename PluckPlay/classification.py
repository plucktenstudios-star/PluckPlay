import re
import unicodedata


def normalize(value):
    return ''.join(char for char in unicodedata.normalize('NFKD', value.casefold())
                   if not unicodedata.combining(char))


def words(value):
    return ' ' + ' '.join(re.findall(r'[^\W_]+', normalize(value))) + ' '


def match_phrases(groups):
    return {label: re.compile(r'(?<!\w)(?:' + '|'.join(re.escape(words(phrase).strip()) for phrase in phrases)
                              + r')(?!\w)') for label, phrases in groups.items()}


GENRES = match_phrases({
    'Super-heróis': ('herói', 'heróis', 'super heroi', 'super herois', 'superheroi', 'superherois', 'superhero', 'superheroes'),
    'Ação': ('ação', 'action'), 'Aventura': ('aventura', 'adventure'),
    'Animação': ('animação', 'animation', 'animados'), 'Anime': ('anime', 'animes'),
    'Comédia': ('comédia', 'comedy'), 'Drama': ('drama',), 'Terror': ('terror', 'horror'),
    'Suspense': ('suspense', 'thriller'), 'Romance': ('romance', 'romântico'),
    'Ficção científica': ('ficção científica', 'sci fi', 'science fiction'),
    'Fantasia': ('fantasia', 'fantasy'), 'Documentário': ('documentário', 'documentários', 'documentary'),
    'Crime': ('crime', 'policial'), 'Guerra': ('guerra', 'war'), 'Família': ('família', 'family', 'infantil'),
    'Faroeste': ('faroeste', 'western'), 'Musical': ('musical', 'musicais'),
})

STUDIOS = match_phrases({
    'Marvel': ('marvel', 'mcu'), 'DC': ('dc', 'dceu', 'dc comics', 'dc studios'),
    'Pixar': ('pixar',), 'Disney': ('disney', 'walt disney'), 'DreamWorks': ('dreamworks', 'dream works'),
    'Warner Bros.': ('warner', 'warner bros', 'warner brothers'), 'Universal': ('universal', 'universal pictures', 'universal studios'),
    'Sony': ('sony', 'sony pictures', 'columbia pictures', 'tristar pictures'), 'Paramount': ('paramount',),
    '20th Century': ('20th century',), 'Lionsgate': ('lionsgate',), 'A24': ('a24',),
    'Studio Ghibli': ('studio ghibli', 'ghibli'), 'Illumination': ('illumination',),
})

FRANCHISES = match_phrases({
    'Marvel': ('vingadores', 'avengers', 'homem de ferro', 'iron man', 'pantera negra', 'black panther',
               'homem aranha', 'spider man', 'guardiões da galáxia', 'guardians of the galaxy',
               'doutor estranho', 'doctor strange', 'capitão américa', 'captain america', 'deadpool',
               'homem formiga', 'ant man', 'x men', 'quarteto fantástico', 'fantastic four', 'wolverine',
               'viúva negra', 'black widow', 'capitã marvel', 'thor ragnarok', 'thor amor e trovão',
               'thor love and thunder', 'incrível hulk', 'incredible hulk', 'venom tempo de carnificina'),
    'DC': ('batman', 'superman', 'liga da justiça', 'justice league', 'mulher maravilha', 'wonder woman',
           'aquaman', 'besouro azul', 'blue beetle', 'adão negro', 'black adam', 'shazam', 'supergirl',
           'esquadrão suicida', 'suicide squad', 'coringa folie a deux'),
    'Pixar': ('toy story', 'divertida mente', 'inside out', 'procurando nemo', 'finding nemo',
              'procurando dory', 'finding dory', 'os incríveis', 'the incredibles', 'monstros sa',
              'monsters inc', 'ratatouille', 'wall e'),
    'Disney': ('frozen uma aventura congelante', 'moana um mar de aventuras', 'a bela e a fera', 'o rei leão', 'the lion king'),
    'DreamWorks': ('shrek', 'kung fu panda', 'como treinar o seu dragão', 'how to train your dragon',
                   'os croods', 'the croods', 'gato de botas o último pedido', 'puss in boots the last wish',
                   'o poderoso chefinho', 'the boss baby', 'bee movie'),
    'Studio Ghibli': ('a viagem de chihiro', 'spirited away', 'meu amigo totoro', 'my neighbor totoro',
                      'princesa mononoke', 'princess mononoke', 'castelo animado', 'howl s moving castle'),
    'Illumination': ('meu malvado favorito', 'despicable me', 'minions a origem de gru', 'the rise of gru'),
})


def movie_tags(name, group, genre, studio):
    genre_words, studio_words, title_words = words(group + ' ' + genre), words(group + ' ' + studio), words(name)
    genres = {label for label, pattern in GENRES.items() if pattern.search(genre_words)}
    collections = {label for label, pattern in STUDIOS.items() if pattern.search(studio_words)}
    collections.update(label for label, pattern in FRANCHISES.items() if pattern.search(title_words))
    if not collections.isdisjoint(('Marvel', 'DC')):
        genres.add('Super-heróis')
    if not collections.isdisjoint(('Pixar', 'Studio Ghibli', 'Illumination')):
        genres.add('Animação')
    return [('genre', label) for label in sorted(genres)] + [('studio', label) for label in sorted(collections)]
