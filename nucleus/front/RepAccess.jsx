import React from 'react';
import {Link} from 'react-router-dom';
import Page from '@/components/shell/Page';
import {ReportText} from './Operations';
import procedure from './RepAccess.md?raw';

export default function RepAccess() {
  const body=procedure.replace(/^---[\s\S]*?---\s*/, '').replace(/\[Open Nucleus training\][^\n]+$/m,'');
  return <Page><article className="doc-body mx-auto max-w-4xl space-y-4 pb-12"><ReportText text={body}/>
    <Link to="/onboarding" className="inline-block underline">Open Nucleus training</Link>
  </article></Page>;
}
