import * as Tabs from '@radix-ui/react-tabs'
import { AudioWaveform, Scissors, Wand2 } from 'lucide-react'
import { FillerPanel } from './FillerPanel'
import { SilencePanel } from './SilencePanel'
import { StudioSoundPanel } from './StudioSoundPanel'
import { useEditor } from '../../store/useEditor'

const TABS = [
  { value: 'fillers', label: 'Fillers', icon: AudioWaveform },
  { value: 'silences', label: 'Pauses', icon: Scissors },
  { value: 'studio', label: 'Studio', icon: Wand2 },
]

export function Inspector() {
  const fillers = useEditor((s) => s.fillers)

  return (
    <Tabs.Root defaultValue="fillers" className="flex h-full flex-col">
      <Tabs.List className="flex shrink-0 border-b border-ink-800 bg-ink-900 px-2">
        {TABS.map(({ value, label, icon: Icon }) => (
          <Tabs.Trigger
            key={value}
            value={value}
            className="relative flex flex-1 items-center justify-center gap-1.5 px-2 py-2.5 text-xs font-medium text-ink-400 transition hover:text-ink-200 data-[state=active]:text-ink-50 data-[state=active]:after:absolute data-[state=active]:after:inset-x-2 data-[state=active]:after:bottom-0 data-[state=active]:after:h-0.5 data-[state=active]:after:rounded-full data-[state=active]:after:bg-accent-500"
          >
            <Icon size={13} />
            {label}
            {value === 'fillers' && fillers && fillers.total_count > 0 && (
              <span className="rounded bg-ink-800 px-1 font-mono text-[10px] tabular-nums text-ink-300">
                {fillers.total_count}
              </span>
            )}
          </Tabs.Trigger>
        ))}
      </Tabs.List>

      <div className="min-h-0 flex-1 overflow-y-auto">
        <Tabs.Content value="fillers" className="animate-in">
          <FillerPanel />
        </Tabs.Content>
        <Tabs.Content value="silences" className="animate-in">
          <SilencePanel />
        </Tabs.Content>
        <Tabs.Content value="studio" className="animate-in">
          <StudioSoundPanel />
        </Tabs.Content>
      </div>
    </Tabs.Root>
  )
}
