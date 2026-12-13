import { Chassis } from '@/components/Chassis'
import { Dimensions } from '@/components/Dimensions'
import { ModuleBays } from '@/components/ModuleBay'

/** The locked parametric backdrop you design into. */
export function Cart() {
  return (
    <group>
      <Chassis />
      <ModuleBays />
      <Dimensions />
    </group>
  )
}
