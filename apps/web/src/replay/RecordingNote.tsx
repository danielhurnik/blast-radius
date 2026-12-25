import { date } from '@blast-radius/ui';
import { useSystem } from '../api/queries';

const REPOSITORY = 'https://github.com/danielhurnik/blast-radius';

/** Has to be seen at once: nothing on this page is computed while somebody watches. */
export function RecordingNote() {
  const { data: system } = useSystem();
  return (
    <p className="ml-auto text-ink-soft">
      <strong className="font-semibold text-ink">Recording</strong>
      {system && ` of a real run with ${system.model} on one ordinary computer, ${date(system.started_at)}`}.{' '}
      <a href={REPOSITORY} className="text-ink underline underline-offset-3">
        Run it on yours
      </a>
    </p>
  );
}
