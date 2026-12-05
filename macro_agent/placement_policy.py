"""Placement-only, typed source proposals. The caller cannot supply C++ or paths."""
from dataclasses import asdict, dataclass
import hashlib
import json
import re


MACRO = 'src/platform/tool_manager/tool_api/ipl_io/ipl_io.cpp'
STANDARD = 'src/operation/iPL/source/solver/nesterov/Nesterov.cc'
ORIGINAL = {MACRO: '66667e48ec59aa87d4f59b5fd8c146fa2d322f2398a85d9a9cf280ffde86e1d2',
            STANDARD: '350cf5783dad022222fe2209cab1b61a980380680de068983376d19d331952d9'}
CASE = 'sky130_sram_pair'
PROTOCOL = 'dual-sram-placement-refinement-v1'


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(',', ':')).encode()).hexdigest()


@dataclass(frozen=True)
class Policy:
    # Signed fraction of remaining legal travel, independently on each axis.
    macro_x: int = 0
    macro_y: int = 0
    # Mix base and squared momentum, then apply an upper bound (percent).
    momentum_curve: int = 0
    momentum_cap: int = 100

    @classmethod
    def parse(cls, data):
        if not isinstance(data, dict) or set(data) != set(asdict(cls())):
            raise ValueError('Expected exactly four placement policy fields')
        bounds = {'macro_x': (-100, 100), 'macro_y': (-100, 100),
                  'momentum_curve': (0, 100), 'momentum_cap': (1, 100)}
        for key, (low, high) in bounds.items():
            if type(data[key]) is not int or not low <= data[key] <= high:
                raise ValueError('Invalid placement policy field ' + key)
        return cls(**data)

    def render(self, path, source):
        if hashlib.sha256(source.encode()).hexdigest() != ORIGINAL[path]:
            raise ValueError('Unqualified iEDA source ' + path)
        if path == STANDARD:
            if not self.momentum_curve and self.momentum_cap == 100:
                return source
            line = 'float coeff = (_current_parameter - 1.0) / _next_parameter;'
            return source.replace(line, line + f'''
  const float blend = {self.momentum_curve}.0f / 100.0f;
  coeff = std::min({self.momentum_cap}.0f / 100.0f, coeff * (1.0f - blend + blend * coeff));''')
        if not self.macro_x and not self.macro_y:
            return source
        # Rigid translation preserves relative spacing for the movable group.
        # Fixed macros are obstacles; reject an intersecting translation as a unit.
        body = r'''bool PlacerIO::runMacroPlacement()
{
  auto* core = dmInst->get_idb_layout()->get_core()->get_bounding_box();
  auto& instances = dmInst->get_idb_design()->get_instance_list()->get_instance_list();
  int lx = core->get_high_x(), ly = core->get_high_y();
  int ux = core->get_low_x(), uy = core->get_low_y();
  std::vector<idb::IdbInstance*> movable, obstacles;
  for (auto* inst : instances) {
    if (inst->is_fixed()) {
      obstacles.push_back(inst);
    } else if (inst->get_cell_master()->is_block() && inst->is_placed()) {
      movable.push_back(inst);
      auto* box = inst->get_bounding_box();
      lx = std::min(lx, box->get_low_x());
      ly = std::min(ly, box->get_low_y());
      ux = std::max(ux, box->get_high_x());
      uy = std::max(uy, box->get_high_y());
    }
  }
  if (movable.empty()) return true;
  auto travel = [](int pct, int lower, int upper) -> int {
    return static_cast<int>(static_cast<int64_t>(pct) * std::max(0, pct < 0 ? lower : upper) / 100);
  };
  const int dx = travel(X_PERCENT, lx - core->get_low_x(), core->get_high_x() - ux);
  const int dy = travel(Y_PERCENT, ly - core->get_low_y(), core->get_high_y() - uy);
  for (auto* inst : movable) {
    auto* a = inst->get_bounding_box();
    for (auto* obs : obstacles) {
      auto* b = obs->get_bounding_box();
      if (a->get_low_x()+dx < b->get_high_x() && a->get_high_x()+dx > b->get_low_x()
          && a->get_low_y()+dy < b->get_high_y() && a->get_high_y()+dy > b->get_low_y()) return true;
    }
  }
  for (auto* inst : movable) {
    auto* origin = inst->get_coordinate();
    inst->set_coodinate(origin->get_x()+dx, origin->get_y()+dy);
  }
  return true;
}'''
        body = body.replace('X_PERCENT', str(self.macro_x)).replace('Y_PERCENT', str(self.macro_y))
        return re.sub(r'bool PlacerIO::runMacroPlacement\(\)\n\{.*?\n\}', body, source, count=1, flags=re.S)
