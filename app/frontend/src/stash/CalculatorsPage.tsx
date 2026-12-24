import { useState, type ReactNode } from 'react';
import { AlertTriangle } from 'lucide-react';
import { useApp } from '../projects/app.ts';
import { StudioHeading } from '../projects/WorkshopNav.tsx';
import { fill } from '../projects/text.ts';
import { getLanguageLocale } from '../utils/translations.js';
import {
  area, fromCm, mul, resize, stitchesFor, toCm, toNumber, typed, typedCount, yarnForArea, yarnForSquares,
  type Estimate, type Length, type Q, type Rounding, type Shape,
} from './calc.ts';
import { SOURCES, STANDARD, STEEL, ambiguous } from './hooks.ts';
import { shapingText } from './shapingText.ts';
import { Field } from './parts.tsx';
import { StashTabs, type StashView } from './StashPage.tsx';

const ROUNDINGS: Rounding[] = ['nearest', 'up', 'down'];
const CALCULATORS = ['gauge', 'resize', 'shaping', 'yarn', 'hooks'] as const;

function useFields<T extends Record<string, string>>(first: T) {
  const [values, setValues] = useState(first);
  const bind = (key: keyof T) => ({ value: values[key]!, onChange: (event: { target: { value: string } }) => setValues(current => ({ ...current, [key]: event.target.value })) });
  return [values, bind] as const;
}

function useFormat() {
  const { language } = useApp();
  return (value: Q, digits = 2) => toNumber(value).toLocaleString(getLanguageLocale(language), { maximumFractionDigits: digits });
}

function Number_({ label, hint, ...input }: { label: string; hint?: string; value: string; onChange: (event: { target: { value: string } }) => void; whole?: boolean }) {
  const { whole, ...bound } = input;
  const bad = bound.value.trim() !== '' && (whole ? typedCount(bound.value) === null : typed(bound.value) === null);
  const { t } = useApp();
  return <Field label={label} hint={bad ? t(whole ? 'calcBadCount' : 'calcBadNumber') : hint}>
    <input inputMode={whole ? 'numeric' : 'decimal'} autoComplete="off" maxLength={12} aria-invalid={bad} {...bound} /></Field>;
}

function Choice({ label, options, ...bound }: { label: string; options: [string, string][]; value: string; onChange: (event: { target: { value: string } }) => void }) {
  return <Field label={label}><select {...bound}>{options.map(([value, text]) => <option key={value} value={value}>{text}</option>)}</select></Field>;
}

/** The result, how it was worked out and what it assumes. Nothing is shown while something is missing. */
function Result({ ready, children, how, notes }: { ready: boolean; children?: ReactNode; how?: string; notes?: string[] }) {
  const { t } = useApp();
  return (
    <div className="calc-result" role="status" data-ready={ready}>
      {ready ? children : <p>{t('calcMissing')}</p>}
      {ready && how && <p className="calc-how"><strong>{t('calcHow')}</strong> {how}</p>}
      {notes && notes.length > 0 && <ul>{notes.map(note => <li key={note}>{note}</li>)}</ul>}
    </div>
  );
}

function Gauge() {
  const { t } = useApp();
  const show = useFormat();
  const [v, bind] = useFields({ stitches: '', rows: '', width: '10', height: '10', swatchUnit: 'cm', wantWidth: '', wantHeight: '', unit: 'cm', rounding: 'nearest', multiple: '1', extra: '0' });
  const lengths: [string, string][] = [['cm', 'cm'], ['in', t('calcInches')]];
  const multiple = typedCount(v.multiple, 1000);
  const extra = v.extra.trim() === '0' || !v.extra.trim() ? 0 : typedCount(v.extra, 1000);
  const line = (count: string, size: string, want: string, repeat: number | null, plus: number | null) => {
    const [c, s, w] = [typed(count), typed(size), typed(want)];
    if (!c || !s || !w || repeat === null || plus === null) return null;
    const [swatch, target] = [toCm(s, v.swatchUnit as Length), toCm(w, v.unit as Length)];
    const fit = stitchesFor(target, c, swatch, v.rounding as Rounding, repeat, plus);
    return { ...fit, how: `${show(target)} cm × ${show(c)} ÷ ${show(swatch)} cm = ${show(fit.exact)}` };
  };
  const [wide, high] = [line(v.stitches, v.width, v.wantWidth, multiple, extra), line(v.rows, v.height, v.wantHeight, 1, 0)];
  const measured = (size: Q) => `${show(fromCm(size, v.unit as Length))} ${v.unit === 'in' ? t('calcInches') : 'cm'}`;
  return (
    <>
      <p>{t('calcGaugeIntro')}</p>
      <div className="stash-form">
        <Number_ label={t('calcSwatchStitches')} {...bind('stitches')} />
        <Number_ label={t('calcSwatchWidth')} {...bind('width')} />
        <Number_ label={t('calcSwatchRows')} {...bind('rows')} />
        <Number_ label={t('calcSwatchHeight')} {...bind('height')} />
        <Choice label={t('calcSwatchUnit')} options={lengths} {...bind('swatchUnit')} />
        <Number_ label={t('calcWantWidth')} {...bind('wantWidth')} />
        <Number_ label={t('calcWantHeight')} {...bind('wantHeight')} />
        <Choice label={t('calcWantUnit')} options={lengths} {...bind('unit')} />
        <Choice label={t('calcRounding')} options={ROUNDINGS.map(item => [item, t(`rounding_${item}`)])} {...bind('rounding')} />
        <Number_ label={t('calcMultiple')} hint={t('calcMultipleHint')} whole {...bind('multiple')} />
        <Field label={t('calcExtra')}><input inputMode="numeric" maxLength={4} {...bind('extra')} /></Field>
      </div>
      <Result ready={Boolean(wide || high)} how={[wide?.how, high?.how].filter(Boolean).join('; ')} notes={[t('calcGaugeNote')]}>
        {wide && <p className="calc-answer" data-answer="stitches">{fill(t('calcStitches'), { n: wide.count, size: measured(wide.size) })}</p>}
        {high && <p className="calc-answer" data-answer="rows">{fill(t('calcRows'), { n: high.count, size: measured(high.size) })}</p>}
      </Result>
    </>
  );
}

function Resize() {
  const { t } = useApp();
  const show = useFormat();
  const [v, bind] = useFields({ count: '', pattern: '', own: '', rounding: 'nearest' });
  const [count, pattern, own] = [typedCount(v.count), typed(v.pattern), typed(v.own)];
  const result = count && pattern && own ? resize(count, pattern, own, v.rounding as Rounding) : null;
  return (
    <>
      <p>{t('calcResizeIntro')}</p>
      <div className="stash-form">
        <Number_ label={t('calcPatternCount')} whole {...bind('count')} />
        <Number_ label={t('calcPatternGauge')} {...bind('pattern')} />
        <Number_ label={t('calcOwnGauge')} {...bind('own')} />
        <Choice label={t('calcRounding')} options={ROUNDINGS.map(item => [item, t(`rounding_${item}`)])} {...bind('rounding')} />
      </div>
      <Result ready={Boolean(result)} how={result ? `${count} × ${show(own!)} ÷ ${show(pattern!)} = ${show(result.exact)}` : ''} notes={[t('calcResizeNote')]}>
        {result && <p className="calc-answer" data-answer="resize">{fill(t('calcResizeResult'), { n: result.count })}</p>}
      </Result>
    </>
  );
}

function Shaping() {
  const { t } = useApp();
  const [v, bind] = useFields({ start: '', target: '', worked: 'round' });
  const result = shapingText(t, v.start, v.target, v.worked as 'round' | 'row');
  return (
    <>
      <p>{t('calcShapingIntro')}</p>
      <div className="stash-form">
        <Number_ label={t('toolCalcCurrent')} whole {...bind('start')} />
        <Number_ label={t('toolCalcTarget')} whole {...bind('target')} />
        <Choice label={t('calcWorked')} options={[['round', t('calcInRounds')], ['row', t('calcInRows')]]} {...bind('worked')} />
      </div>
      <div className="calc-result" role="status" data-ready={result.ok}>
        <p>{result.summary}</p>
        {result.ok && <p className="calc-answer" data-answer="shaping">{result.steps}</p>}
        {result.ok && <p className="calc-how">{result.check}</p>}
        <ul><li>{t('calcShapingNote')}</li></ul>
      </div>
    </>
  );
}

const SHAPES = ['blanket', 'squares', 'hat', 'sphere', 'tube', 'cone'] as const;

function Yarn() {
  const { t } = useApp();
  const show = useFormat();
  const [v, bind] = useFields({
    shape: 'blanket', unit: 'cm', yarnUnit: 'g', swatchWidth: '10', swatchHeight: '10', swatchYarn: '', width: '', height: '', around: '',
    ends: '1', squares: '', perSquare: '', allowance: '10', perSkein: '',
  });
  const kind = v.shape as typeof SHAPES[number];
  const unit = v.unit as Length;
  const cm = (text: string) => { const value = typed(text); return value && toCm(value, unit); };
  const allowance = v.allowance.trim() === '0' ? 0 : typedCount(v.allowance, 100);
  const perSkein = v.perSkein.trim() ? typed(v.perSkein) : null;
  const [around, height, width] = [cm(v.around), cm(v.height), cm(v.width)];
  const ends = Number(v.ends);
  const item: Shape | null = kind === 'blanket' ? (width && height ? { shape: kind, width, height } : null)
    : kind === 'sphere' ? (around ? { shape: kind, around } : null)
      : kind === 'squares' || !around || !height ? null
        : kind === 'hat' ? { shape: kind, around, height }
          : kind === 'tube' ? { shape: kind, around, height, ends: ends as 0 | 1 | 2 } : { shape: kind, around, height, ends: (ends ? 1 : 0) };
  const [sw, sh, sy] = [cm(v.swatchWidth), cm(v.swatchHeight), typed(v.swatchYarn)];
  const [squares, perSquare] = [typedCount(v.squares), typed(v.perSquare)];
  let result: Estimate | null = null;
  let how = '';
  if (allowance !== null && !(v.perSkein.trim() && !perSkein)) {
    if (kind === 'squares' && squares && perSquare) {
      result = yarnForSquares(squares, perSquare, allowance, perSkein);
      how = `${squares} × ${show(perSquare)} ${v.yarnUnit} + ${allowance} % = ${show(result.exact)} ${v.yarnUnit}`;
    } else if (item && sw && sh && sy) {
      const fabric = area(item);
      const swatch = mul(sw, sh);
      result = yarnForArea(fabric, swatch, sy, allowance, perSkein);
      how = `${show(fabric)} cm² × ${show(sy)} ${v.yarnUnit} ÷ ${show(swatch)} cm² + ${allowance} % = ${show(result.exact)} ${v.yarnUnit}`;
    }
  }
  const size = (label: string, key: 'width' | 'height' | 'around') => <Number_ label={t(label)} {...bind(key)} />;
  return (
    <>
      <p>{t('calcYarnIntro')}</p>
      <div className="stash-form">
        <Choice label={t('calcShape')} options={SHAPES.map(name => [name, t(`shape_${name}`)])} {...bind('shape')} />
        <Choice label={t('calcYarnUnit')} options={[['g', t('unitLong_g')], ['m', t('unitLong_m')]]} {...bind('yarnUnit')} />
        {kind === 'squares' ? <>
          <Number_ label={t('calcSquares')} whole {...bind('squares')} />
          <Number_ label={t('calcPerSquare')} hint={t('calcPerSquareHint')} {...bind('perSquare')} />
        </> : <>
          <Choice label={t('calcWantUnit')} options={[['cm', 'cm'], ['in', t('calcInches')]]} {...bind('unit')} />
          <Number_ label={t('calcSwatchWidth')} {...bind('swatchWidth')} />
          <Number_ label={t('calcSwatchHeight')} {...bind('swatchHeight')} />
          <Number_ label={t('calcSwatchYarn')} hint={t('calcSwatchYarnHint')} {...bind('swatchYarn')} />
          {kind === 'blanket' && size('calcWantWidth', 'width')}
          {kind !== 'blanket' && size('calcAround', 'around')}
          {kind !== 'sphere' && size(kind === 'blanket' ? 'calcWantHeight' : 'calcTall', 'height')}
          {(kind === 'tube' || kind === 'cone') && <Choice label={t('calcEnds')} {...bind('ends')}
            options={(kind === 'tube' ? ['0', '1', '2'] : ['0', '1']).map(n => [n, t(`calcEnds_${n}`)])} />}
        </>}
        <Number_ label={t('calcAllowance')} hint={t('calcAllowanceHint')} whole={v.allowance.trim() !== '0'} {...bind('allowance')} />
        <Number_ label={fill(t('calcPerSkein'), { unit: t(`unitLong_${v.yarnUnit}`) })} hint={t('calcOptional')} {...bind('perSkein')} />
      </div>
      <Result ready={Boolean(result)} how={how} notes={[t(`assume_${kind}`), t('assume_all')]}>
        {result && <p className="calc-answer" data-answer="yarn">{fill(t('calcYarnResult'), { n: result.amount, unit: t(`unitLong_${v.yarnUnit}`) })}
          {result.skeins !== null && ` ${fill(t('calcYarnSkeins'), { n: result.skeins })}`}</p>}
      </Result>
    </>
  );
}

function Hooks() {
  const { t } = useApp();
  const [steel, setSteel] = useState(false);
  const [search, setSearch] = useState('');
  const table = steel ? STEEL : STANDARD;
  const wanted = search.trim().toLowerCase().replace(',', '.');
  const rows = table.filter(hook => !wanted || [hook.mm, hook.us, hook.uk].some(name => name.toLowerCase().split(/[/-]/).concat(name.toLowerCase()).includes(wanted)));
  return (
    <>
      <p>{t('calcHooksIntro')}</p>
      <div className="projects-filter stash-types" role="group" aria-label={t('stashHookType')}>
        <button type="button" aria-pressed={!steel} onClick={() => setSteel(false)}>{t('hookType_standard')}</button>
        <button type="button" aria-pressed={steel} onClick={() => setSteel(true)}>{t('hookType_steel')}</button>
      </div>
      <Field label={t('calcHookSearch')}><input value={search} maxLength={10} onChange={event => setSearch(event.target.value)} /></Field>
      <table className="hook-table">
        <thead><tr><th scope="col">mm</th><th scope="col">US</th><th scope="col">UK</th><th scope="col">{t('inventoryNotes')}</th></tr></thead>
        <tbody>
          {rows.map(hook => {
            const shared = ambiguous(hook, table);
            return (
              <tr key={hook.mm}>
                <th scope="row">{hook.mm}</th><td>{hook.us || '–'}</td><td>{hook.uk || '–'}</td>
                <td>
                  {shared.length > 0 && <span className="hook-warning"><AlertTriangle size={14} /> {fill(t('calcHookShared'), { names: shared.join(', ') })}</span>}
                  {hook.other && <span>{fill(t('calcHookOther'), { name: hook.other })}</span>}
                </td>
              </tr>
            );
          })}
          {!rows.length && <tr><td colSpan={4}>{t('noResults')}</td></tr>}
        </tbody>
      </table>
      <p className="project-hint">{t('calcHookDash')} {t(steel ? 'calcHookSteel' : 'calcHookUk')}</p>
      <p className="project-hint">{t('calcSources')}{' '}
        <a href={steel ? SOURCES.steel.url : SOURCES.us.url} target="_blank" rel="noreferrer">{SOURCES.us.name}</a>
        {!steel && <> (US), <a href={SOURCES.uk.url} target="_blank" rel="noreferrer">{SOURCES.uk.name}</a> (UK)</>}
      </p>
    </>
  );
}

const PANELS = { gauge: Gauge, resize: Resize, shaping: Shaping, yarn: Yarn, hooks: Hooks };

export default function CalculatorsPage({ onNavigate, onOpenTools }: { onNavigate: (view: StashView) => void; onOpenTools?:()=>void }) {
  const { t } = useApp();
  const [open, setOpen] = useState<typeof CALCULATORS[number]>('gauge');
  const Panel = PANELS[open];
  return (
    <div className="projects-page stash-page">
      <StashTabs view="calculators" onNavigate={onNavigate} />
      <header className="projects-head"><div><StudioHeading>{t('calcTitle')}</StudioHeading><p>{t('calcIntro')}</p></div>
        {onOpenTools&&<button type="button" className="project-button" onClick={onOpenTools}>{t('toolbarTitleGlobal')}</button>}
      </header>
      <div className="projects-filter" role="group" aria-label={t('calcTitle')}>
        {CALCULATORS.map(item => <button type="button" key={item} aria-pressed={open === item} onClick={() => setOpen(item)}>{t(`calcTab_${item}`)}</button>)}
      </div>
      <section className="calc-panel" aria-label={t(`calcTab_${open}`)}><Panel /></section>
    </div>
  );
}
