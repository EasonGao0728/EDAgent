#include <fstream>
#include <string>
#include <vector>

#include "idm.h"

int main(int argc, char** argv) {
  if (argc != 6) return 2;
  auto* database = idm::DataManager::getInstance();
  if (!database->readLef(std::vector<std::string>{argv[1]}, true)
      || !database->readLef(std::vector<std::string>{argv[2], argv[3]})
      || !database->readDef(argv[4])) return 3;
  const auto [clean, disconnected, single_pin, nets] = database->isAllNetConnected();
  std::ofstream report(argv[5]);
  report << "nets " << nets << "\ndisconnected " << disconnected.size()
         << "\nsingle_pin " << single_pin.size() << "\nclean " << clean << '\n';
  for (const auto& net : disconnected) report << "open_net " << net << '\n';
  report.close();
  return report && nets > 0 ? 0 : 4;
}
