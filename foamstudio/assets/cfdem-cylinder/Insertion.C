// Execute the generated DEM schedule through CFDEM's collective command API.
// input->one("include ...") only switches the input stream; it does not read it.
#include "liggghtsCommandModel.H"
#include "cfdemCloud.H"
#include "dataExchangeModel.H"
#include "addToRunTimeSelectionTable.H"
#include <fstream>
#include <string>
#include <vector>

namespace Foam
{
class foamlsnInsertion : public liggghtsCommandModel
{
    std::vector<std::string> commands_;
public:
    TypeName("foamlsnInsertion");
    foamlsnInsertion(const dictionary& dict, cfdemCloud& cloud, int index)
    : liggghtsCommandModel(dict, cloud, index)
    {
        runEveryCouplingStep_ = true;
        commandLines_ = 0;
    }
    const char* command(int index) { return commands_.at(index).c_str(); }
    word name() { return "foamlsnInsertion"; }
    bool runCommand(int couplingStep)
    {
        const int interval = particleCloud_.dataExchangeM().couplingInterval();
        const std::string path = "../DEM/schedule/" +
            std::to_string((couplingStep - 1) * interval) + ".in";
        std::ifstream input(path);
        if (!input.good())
        {
            FatalErrorInFunction << "Missing DEM insertion schedule: " << path.c_str()
                << abort(FatalError);
        }
        commands_.clear();
        std::string line;
        while (std::getline(input, line))
        {
            if (!line.empty() && line.back() == '\r') line.pop_back();
            if (!line.empty() && line[0] != '#') commands_.push_back(line);
        }
        commandLines_ = commands_.size();
        return true;
    }
};
defineTypeNameAndDebug(foamlsnInsertion, 0);
addToRunTimeSelectionTable(liggghtsCommandModel, foamlsnInsertion, dictionary);
}
