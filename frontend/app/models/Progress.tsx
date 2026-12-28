'use client';
import {useEffect,useState} from 'react';

/** Waiting state for operations that can take minutes: what is running, for how long, and how to stop waiting.
 * The label is announced once; the seconds are visual only, so a screen reader is not interrupted every second. */
export default function Progress({label,onCancel}:{label:string;onCancel?:()=>void}){
  const [seconds,setSeconds]=useState(0);
  useEffect(()=>{const started=Date.now(),timer=setInterval(()=>setSeconds(Math.floor((Date.now()-started)/1000)),1000);return()=>clearInterval(timer);},[]);
  return <p><span role="status">{label}</span>{seconds>=3&&<span aria-hidden="true"> · {seconds>=60?`${Math.floor(seconds/60)} min `:''}{seconds%60} s</span>}{onCancel&&<> <button type="button" onClick={onCancel}>Cancel</button></>}</p>;
}
