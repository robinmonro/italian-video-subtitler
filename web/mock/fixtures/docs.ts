// Caption docs by project id. 'stress' and 'single' are generated stress fixtures for
// `npm run shots`; every other id (incl. 'demo', which the E2E suite relies on) gets the
// 4-block sample in captions.json. All ids share the 10 s proxy.mp4, so 'stress' blocks
// after 0:10 lie past the end of the media (the list/sheets are what it stresses).
import sample from './captions.json' with { type: 'json' };

type Doc = Record<string, unknown> & { version: number };

/** 80 chars: the backend's clean_title() limit. */
export const STRESS_TITLE =
  'Intervista completa con la nonna sulla ricetta segreta del ragù alla bolognese 2';

// Same order as PALETTE in src/lib/editor.svelte.ts (all six colours, MAX_SPEAKERS = 6).
const SPEAKERS = [
  { id: 'A', name: 'Marco', color: '#142d78' },
  { id: 'B', name: 'Giulia', color: '#8c0a14' },
  { id: 'C', name: 'Alessandra Bianchi-Ferrari', color: '#6a1b9a' },
  { id: 'D', name: 'Lorenzo', color: '#c25e00' },
  { id: 'E', name: 'Nonna Maria Teresa Esposito', color: '#00796b' },
  { id: 'F', name: 'Pietro', color: '#ad1457' },
];

// [it (with correction markup), en]. The long ones wrap to 2–3 lines at 390 px.
const LINES: [string, string][] = [
  ['Ciao a tutti!', 'Hi everyone!'],
  [
    'Allora, oggi vi faccio vedere come prepara{re>va} il ragù mia nonna quando eravamo piccoli e venivamo a trovarla ogni domenica',
    'So, today I am going to show you how my grandmother made ragù when we were small and came to visit her every Sunday',
  ],
  ['Sì, esatto.', ''],
  ['Ieri ho visto {+gl}i amici -il a Roma>Milano', 'Yesterday I saw my friends in Milan'],
  [
    'Prima di tutto bisogna tagliare la cipolla, la carota e il sedano molto fin{o>i}, perché altrimenti il sugo non viene +bene_come quello della nonna',
    'First of all you have to chop the onion, carrot and celery very finely, otherwise the sauce doesn’t turn out as good as grandma’s',
  ],
  ['Perfetto!', 'Perfect!'],
  ['Mmh…', ''],
  [
    'Non bisogna avere fretta: il ragù deve cuocere almeno tre ore a fuoco bassissimo, mescolando ogni tanto con il cucchiaio di legno',
    'You mustn’t rush: the ragù has to cook for at least three hours on a very low flame, stirring now and then with the wooden spoon',
  ],
  ['E poi -che aggiungiamo il vino ross{a>o}', 'And then we add the red wine'],
  ['Precisamente così, brava.', 'Exactly like that, well done.'],
];

const round = (n: number) => Math.round(n * 1000) / 1000;

function stressDoc(): Doc {
  const blocks = [];
  let t = 0.4;
  for (let i = 0; i < 60; i++) {
    const [it, en] = LINES[i % LINES.length];
    const dur = Math.min(5.5, 0.8 + it.length / 28); // ends just under the 3-minute limit
    blocks.push({
      id: `s${String(i + 1).padStart(4, '0')}`,
      start: round(t),
      end: round(t + dur),
      speaker: SPEAKERS[(i * 5 + Math.floor(i / 6)) % SPEAKERS.length].id,
      lang: 'it',
      it,
      en,
    });
    t += dur + 0.2;
  }
  return { ...structuredClone(sample), speakers: SPEAKERS, blocks } as Doc;
}

function singleDoc(): Doc {
  return {
    ...structuredClone(sample),
    speakers: [SPEAKERS[0]],
    detected_speakers: false,
    blocks: [{ id: 'b0001', start: 0.5, end: 3.2, speaker: 'A', lang: 'it', it: 'Ciao!', en: 'Hi!' }],
  } as Doc;
}

/** A fresh copy of the caption doc for project `id`. */
export function captionDocFor(id: string): Doc {
  if (id === 'stress') return stressDoc();
  if (id === 'single') return singleDoc();
  return structuredClone(sample) as Doc;
}
