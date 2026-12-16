/**
 * Crochet hook sizes as two published tables give them. Nothing is filled in: an empty cell means that the cited
 * source has no name for that size. Read on 15 December 2026.
 *
 * US sizes, standard and steel: Craft Yarn Council.
 * UK sizes: DMC, which gives them from 2.25 to 6 mm only. No source was found for UK steel sizes.
 */
export const SOURCES = {
  us: { name: 'Craft Yarn Council', url: 'https://www.craftyarncouncil.com/standards/hooks-and-needles' },
  steel: { name: 'Craft Yarn Council', url: 'https://www.craftyarncouncil.com/standards/steel-crochet-hook-crochet-thread-sizes' },
  uk: { name: 'DMC', url: 'https://www.dmc.com/technique-crochet-hook-sizes' },
};

export interface Hook { mm: string; us: string; uk: string; other?: string }

/** `other`: the US name that DMC gives for this size where it differs from the Craft Yarn Council's. */
export const STANDARD: Hook[] = ([
  ['2.25', 'B-1', '13'], ['2.5', '', '12', 'C/2'], ['2.75', 'C-2', ''], ['3', '', '11'], ['3.125', 'D', ''], ['3.25', 'D-3', '10'],
  ['3.5', 'E-4', '9'], ['3.75', 'F-5', '9'], ['4', 'G-6', '8'], ['4.25', 'G', ''], ['4.5', '7', '7', 'G/7'], ['5', 'H-8', '6'],
  ['5.25', 'I', ''], ['5.5', 'I-9', '5'], ['5.75', 'J', ''], ['6', 'J-10', '4'], ['6.5', 'K-10½', ''], ['7', '', ''], ['8', 'L-11', ''],
  ['9', 'M/N-13', '', 'N/13'], ['10', 'N/P-15', '', 'P/19'], ['11.5', 'P-16', ''], ['12', '', ''], ['15', 'P/Q', ''], ['15.75', 'Q', ''],
  ['16', 'Q', ''], ['19', 'S', ''], ['25', 'T/U/X', ''], ['30', 'T/X', ''],
] as [string, string, string, string?][]).map(([mm, us, uk, other]) => ({ mm, us, uk, other }));

export const STEEL: Hook[] = ([
  ['3.5', '00'], ['3.25', '0'], ['2.75', '1'], ['2.7', '00'], ['2.55', '0'], ['2.35', '1'], ['2.25', '2'], ['2.2', '2'], ['2.1', '3'],
  ['2', '4'], ['1.9', '5'], ['1.8', '6'], ['1.75', '4/0'], ['1.7', '5'], ['1.65', '7'], ['1.6', '6'], ['1.5', '8/7/2'], ['1.4', '9/8'],
  ['1.3', '10'], ['1.25', '9/4'], ['1.15', '10'], ['1.1', '11'], ['1.05', '11'], ['1', '12/6'], ['0.95', '13'], ['0.9', '14/8'],
  ['0.85', '13'], ['0.75', '14/10'], ['0.6', '12'],
] as [string, string][]).map(([mm, us]) => ({ mm, us, uk: '' }));

const names = (text: string) => text.split(/[/-]/).filter(Boolean);

/** The names of one hook that the same table also uses for another size. Only the millimetres tell these apart. */
export function ambiguous(hook: Hook, table: Hook[]): string[] {
  const others = table.filter(item => item !== hook);
  return [
    ...names(hook.us).filter(name => others.some(item => names(item.us).includes(name))).map(name => `US ${name}`),
    ...(hook.uk && others.some(item => item.uk === hook.uk) ? [`UK ${hook.uk}`] : []),
  ];
}
