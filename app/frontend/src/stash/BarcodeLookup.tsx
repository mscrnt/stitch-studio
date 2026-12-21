import {useState} from 'react';
import {ScanBarcode} from 'lucide-react';
import {useApp} from '../projects/app.ts';
import {TYPE_NAMES,readings,type Barcode,type BarcodeType} from './barcode.ts';
import type {Lot} from './api.ts';
import type {Reference} from './catalog.ts';
import {Field} from './parts.tsx';
import ScanDialog from './ScanDialog.tsx';
import FoundDialog from './FoundDialog.tsx';

/** One lookup for both yarn descriptions and stash lots. Looking never saves stock. */
export default function BarcodeLookup({value,type='',hint,onChange,onAdd,onOpen}: {
  value:string;type?:string;hint?:string;onChange:(value:string,type:string)=>void;
  onAdd:(like?:Lot,reference?:Reference)=>void;onOpen?:(id:string)=>void;
}) {
  const {t}=useApp();
  const [scanning,setScanning]=useState(false),[looking,setLooking]=useState<Barcode|null>(null);
  const found=readings(value.replace(/[ -]/g,''),(type||undefined) as BarcodeType|undefined);
  const accept=(barcode:Barcode)=>{onChange(barcode.digits,barcode.type);setScanning(false);setLooking(barcode);};
  return <>
    <div className="stash-scan" data-lot-barcode>
      <Field label={t('stashBarcode')} hint={hint??(found.length===1?TYPE_NAMES[found[0]!.type]:t('scanTypeHint'))}>
        <input inputMode="numeric" autoComplete="off" maxLength={64} value={value} onChange={event=>onChange(event.target.value,'')}/>
      </Field>
      <button type="button" className="project-button" onClick={()=>setScanning(true)}><ScanBarcode size={20}/>{t('scanTitle')}</button>
      <button type="button" className="project-button" data-lookup-barcode disabled={found.length!==1} onClick={()=>accept(found[0]!)}>{t('barcodeLookUp')}</button>
      {found.length>1&&<Field label={t('scanSeveral')}><select value={type} onChange={event=>onChange(value,event.target.value)}>
        <option value="">{t('stashUnknown')}</option>{found.map(item=><option key={item.type} value={item.type}>{TYPE_NAMES[item.type]}</option>)}
      </select></Field>}
    </div>
    {scanning&&<ScanDialog onClose={()=>setScanning(false)} onFound={accept}/>}
    {looking&&<FoundDialog barcode={looking} onClose={()=>setLooking(null)} onScanAgain={()=>{setLooking(null);setScanning(true);}}
      onOpen={onOpen?id=>{setLooking(null);onOpen(id);}:undefined} onAdd={(lot,reference)=>{setLooking(null);onAdd(lot,reference);}}/>}
  </>;
}
