#include <stdint.h>
#include <stdlib.h>
#include <math.h>

#ifdef _WIN32
#define API __declspec(dllexport)
#else
#define API
#endif

/* Validate and collect four vertices per tetrahedral OpenFOAM cell once. */
API int build_tets(const uint32_t *faces, const uint32_t *owners,
                   const uint32_t *neighbours, uint32_t nf, uint32_t nn,
                   uint32_t nc, uint32_t *tets) {
    uint8_t *counts=calloc(nc,1), *seen=calloc(nc,1);
    if (!counts || !seen) { free(counts);free(seen);return 0; }
    int ok=1;
    for (uint32_t f=0;f<nf && ok;f++) {
        for (unsigned side=0;side<(f<nn?2u:1u);side++) {
            uint32_t cell=side?neighbours[f]:owners[f];
            if (cell>=nc || ++seen[cell]>4) {ok=0;break;}
            for (unsigned j=0;j<3;j++) {
                uint32_t vertex=faces[3*f+j];unsigned k;
                for(k=0;k<counts[cell];k++) if(tets[4*cell+k]==vertex)break;
                if(k==counts[cell]) {
                    if(k==4){ok=0;break;}
                    tets[4*cell+k]=vertex;counts[cell]++;
                }
            }
        }
    }
    for(uint32_t i=0;i<nc && ok;i++)if(counts[i]!=4 || seen[i]!=4)ok=0;
    free(counts);free(seen);return ok;
}

/* Count first, then fill at most four vertices per intersected tetrahedron.
   IDs are native OpenFOAM cell labels, never reordered or renumbered. */
API uint32_t slice_tets(const double *points,const uint32_t *tets,uint32_t nc,
                       int axis,double plane,double *output,uint32_t *labels,uint8_t *sizes) {
    uint32_t count=0;int u=axis==0?1:0, v=axis==2?1:2;
    for(uint32_t cell=0;cell<nc;cell++) {
        const double *p[4];int side[4],below=0;
        for(int k=0;k<4;k++){p[k]=points+3*tets[4*cell+k];side[k]=p[k][axis]<=plane;below+=side[k];}
        if(below==0 || below==4)continue;
        if(!output){count++;continue;}
        double hits[4][3],angles[4],cx=0,cy=0;unsigned n=0;
        for(int a=0;a<4;a++)for(int b=a+1;b<4;b++)if(side[a]!=side[b]) {
            /* Canonical global edge order makes neighbouring intersections equal. */
            const double *lo=p[a],*hi=p[b];
            if(tets[4*cell+a]>tets[4*cell+b]){lo=p[b];hi=p[a];}
            double ratio=(plane-lo[axis])/(hi[axis]-lo[axis]),hit[3];
            for(int k=0;k<3;k++)hit[k]=lo[k]+ratio*(hi[k]-lo[k]);
            hit[axis]=plane;
            unsigned j;for(j=0;j<n;j++)if(hit[u]==hits[j][u] && hit[v]==hits[j][v])break;
            if(j<n)continue;
            for(int k=0;k<3;k++)hits[n][k]=hit[k];
            cx+=hit[u];cy+=hit[v];n++;
        }
        if(n<3)continue;
        cx/=n;cy/=n;
        for(unsigned j=0;j<n;j++)angles[j]=atan2(hits[j][v]-cy,hits[j][u]-cx);
        for(unsigned j=1;j<n;j++)for(unsigned k=j;k>0 && angles[k]<angles[k-1];k--) {
            double t=angles[k];angles[k]=angles[k-1];angles[k-1]=t;
            for(int a=0;a<3;a++){t=hits[k][a];hits[k][a]=hits[k-1][a];hits[k-1][a]=t;}
        }
        for(unsigned j=0;j<n;j++)for(int k=0;k<3;k++)output[count*12+j*3+k]=hits[j][k];
        labels[count]=cell;sizes[count]=(uint8_t)n;count++;
    }
    return count;
}
