// SPDX-License-Identifier: GPL-3.0-or-later
#include "voidFractionModel.H"
#include "forceModel.H"
#include "addToRunTimeSelectionTable.H"
#include "emptyPolyPatch.H"
#include "mathematicalConstants.H"
#include "uniformDimensionedFields.H"
#include "CircleArea.H"

namespace Foam
{
class cylinderVoidFraction : public voidFractionModel
{
    struct Footprint
    {
        std::vector<FoamLSN::Point2> polygon;
        scalar area = 0;
        scalar minX = GREAT, maxX = -GREAT, minY = GREAT, maxY = -GREAT;
    };

    std::vector<Footprint> footprints_;
    mutable double** volumes_ = nullptr;
    vector periodicLengths_;
    vector periodicLow_;

public:
    TypeName("cylinderVoidFraction");

    cylinderVoidFraction(const dictionary& dict, cfdemCloud& cloud)
    :
        voidFractionModel(dict, cloud),
        footprints_(cloud.mesh().nCells()),
        periodicLengths_(dict.subDict(typeName + "Props").lookupOrDefault<vector>("periodicLengths",vector::zero)),
        periodicLow_(dict.subDict(typeName + "Props").lookupOrDefault<vector>("periodicLow",cloud.mesh().bounds().min()))
    {
        maxCellsPerParticle_ = readLabel(dict.subDict(typeName + "Props").lookup("maxCellsPerParticle"));
        const fvMesh& mesh = cloud.mesh();
        const scalar z = mesh.bounds().min().z();
        const scalar thickness = mesh.bounds().max().z() - z;
        forAll(mesh.boundaryMesh(), patchI)
        {
            const polyPatch& patch = mesh.boundaryMesh()[patchI];
            if (!isA<emptyPolyPatch>(patch))
            {
                continue;
            }
            forAll(patch, faceI)
            {
                const face& f = patch[faceI];
                bool bottom = true;
                forAll(f, pointI)
                {
                    bottom = bottom && mag(mesh.points()[f[pointI]].z() - z) < 1e-8*thickness;
                }
                if (!bottom)
                {
                    continue;
                }
                Footprint& shape = footprints_[mesh.faceOwner()[patch.start() + faceI]];
                if (!shape.polygon.empty())
                {
                    FatalErrorInFunction << "A planar cylinder requires one lower empty face per cell."
                                         << exit(FatalError);
                }
                forAll(f, pointI)
                {
                    const point& p = mesh.points()[f[pointI]];
                    shape.polygon.push_back({p.x(), p.y()});
                    shape.minX = min(shape.minX, p.x());
                    shape.maxX = max(shape.maxX, p.x());
                    shape.minY = min(shape.minY, p.y());
                    shape.maxY = max(shape.maxY, p.y());
                }
                shape.area = FoamLSN::area(shape.polygon);
            }
        }
        forAll(mesh.V(), cellI)
        {
            const scalar volume = mesh.V()[cellI];
            const scalar extruded = footprints_[cellI].area * thickness;
            if (extruded <= 0 || mag(extruded - volume) > 1e-6*volume)
            {
                FatalErrorInFunction << "A planar cylinder requires a single XY layer with empty faces in Z."
                                     << exit(FatalError);
            }
        }
    }

    double pointInParticle(int index, vector centre, vector point, double scale) const override
    {
        const scalar radius = scale*particleCloud_.radius(index);
        return radius > 0 ? (sqr(point.x()-centre.x()) + sqr(point.y()-centre.y()))/sqr(radius) - 1 : GREAT;
    }

    double pointInParticle(int index, vector centre, vector point) const override
    {
        return pointInParticle(index, centre, point, 1);
    }

    vector leverArm(const vector& point, const vector& centre) const
    {
        vector delta=point-centre;
        for (int axis=0;axis<2;++axis)
            if (periodicLengths_[axis]>0)
                delta[axis]-=std::round(delta[axis]/periodicLengths_[axis])*periodicLengths_[axis];
        return delta;
    }

    double volume(int index, int slot) const
    {
        return volumes_[index][slot];
    }

    void setvoidFraction(double** const&, double**& voidfractions, double**& weights,
                         double**& volumes, double**& totals) const override
    {
        reAllocArrays();
        resetVoidFractions();
        volumes_ = volumes;
        const fvMesh& mesh = particleCloud_.mesh();
        const scalar thickness = mesh.bounds().max().z() - mesh.bounds().min().z();
        double** ids = particleCloud_.cellIDs();
        for (int index = 0; index < particleCloud_.numberOfParticles(); ++index)
        {
            const vector p = particleCloud_.position(index);
            const scalar radius = particleCloud_.radius(index);
            int count = 0;
            totals[index][0] = 0;
            ids[index][0] = -1;
            voidfractions[index][0] = 1;
            weights[index][0] = volumes[index][0] = 0;
            if (radius > 0)
            {
                const scalar particleVolume = Foam::constant::mathematical::pi*sqr(radius)*thickness;
                std::vector<FoamLSN::Point2> images{{p.x(),p.y()}};
                for (int axis=0;axis<2;++axis)
                {
                    const scalar length=periodicLengths_[axis];
                    if (length<=0) continue;
                    scalar shift=0;
                    if (p[axis]-radius<periodicLow_[axis]) shift=length;
                    else if (p[axis]+radius>periodicLow_[axis]+length) shift=-length;
                    if (!shift) continue;
                    const std::size_t size=images.size();
                    for (std::size_t j=0;j<size;++j)
                    {
                        auto image=images[j];
                        if (axis==0) image.x+=shift; else image.y+=shift;
                        images.push_back(image);
                    }
                }
                forAll(mesh.V(), cellI)
                {
                    const Footprint& cell = footprints_[cellI];
                    scalar area=0;
                    for (const auto& image:images)
                    {
                        if (image.x+radius <= cell.minX || image.x-radius >= cell.maxX ||
                            image.y+radius <= cell.minY || image.y-radius >= cell.maxY) continue;
                        area+=FoamLSN::circleOverlap(cell.polygon,image,radius);
                    }
                    if (area <= 1e-12*min(cell.area, particleVolume/thickness))
                    {
                        continue;
                    }
                    if (count >= maxCellsPerParticle_)
                    {
                        FatalErrorInFunction << "Increase maxCellsPerParticle in cylinderVoidFractionProps."
                                             << exit(FatalError);
                    }
                    const scalar fraction = min(scalar(1), area/cell.area);
                    const scalar volume = fraction*mesh.V()[cellI];
                    ids[index][count] = cellI;
                    voidfractions[index][count] = 1-fraction;
                    weights[index][count] = volume/particleVolume;
                    volumes[index][count] = volume;
                    totals[index][0] += volume;
                    voidfractionNext_[cellI] = max(scalar(0), voidfractionNext_[cellI]-fraction);
                    ++count;
                }
            }
            cellsPerParticle_[index][0] = count;
        }
        voidfractionNext_.correctBoundaryConditions();
    }
};

defineTypeNameAndDebug(cylinderVoidFraction, 0);
addToRunTimeSelectionTable(voidFractionModel, cylinderVoidFraction, dictionary);

class cylinderIBForce : public forceModel
{
    const volVectorField& velocity_;
    const volScalarField& pressure_;
    const uniformDimensionedVectorField& gravity_;
    const cylinderVoidFraction& cylinder_;

public:
    TypeName("cylinderIBForce");

    cylinderIBForce(const dictionary& dict, cfdemCloud& cloud)
    :
        forceModel(dict, cloud),
        velocity_(cloud.mesh().lookupObject<volVectorField>("U")),
        pressure_(cloud.mesh().lookupObject<volScalarField>("p")),
        gravity_(cloud.mesh().lookupObject<uniformDimensionedVectorField>("g")),
        cylinder_(refCast<const cylinderVoidFraction>(cloud.voidFractionM()))
    {
        dictionary props(dict.subDict(typeName + "Props"));
        setForceSubModels(props);
        forceSubM(0).setSwitches(1, true); // Send these forces directly to DEM.
        for (int i = 0; i < nrForceSubModels(); ++i)
        {
            forceSubM(i).readSwitches();
            forceSubM(i).setupCommunication();
        }
    }

    void setForce() const override
    {
        const volVectorField& forceDensity = forceSubM(0).IBDragPerV(velocity_, pressure_);
        const volScalarField& density = forceSubM(0).rhoField();
        for (int index = 0; index < particleCloud_.numberOfParticles(); ++index)
        {
            vector force(vector::zero);
            scalar torque = 0;
            const vector centre = particleCloud_.position(index);
            for (int slot = 0; slot < particleCloud_.cellsPerParticle()[index][0]; ++slot)
            {
                const label cellI = particleCloud_.cellIDs()[index][slot];
                const scalar volume = cylinder_.volume(index, slot);
                const vector drag = volume*forceDensity[cellI];
                force += drag - volume*density[cellI]*gravity_.value();
                const vector arm = cylinder_.leverArm(velocity_.mesh().C()[cellI],centre);
                torque += (arm ^ drag).z();
            }
            force.z() = 0;
            forceSubM(0).partToArray(index, force, vector::zero);
            double* demTorque = particleCloud_.DEMTorques()[index];
            demTorque[0] = demTorque[1] = 0;
            demTorque[2] = torque;
        }
    }
};

defineTypeNameAndDebug(cylinderIBForce, 0);
addToRunTimeSelectionTable(forceModel, cylinderIBForce, dictionary);
}
