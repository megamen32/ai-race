#include "/home/roomhacker/worktrees/ai-race/v10-regime-search-20261212/versions/v10/kernel.cpp"

extern "C" void numerical_shocks_v10(uint64_t seed,int paths,int years,int countries,double*out) {
    const int channels[13]={0,1,2,3,4,8,11,12,30,31,32,140,141};
    size_t index=0;
    for(int path=0;path<paths;++path)for(int year=0;year<years;++year)for(int country=0;country<countries;++country){
        for(int channel:channels)out[index++]=v10::uniform(seed,path,year,country,channel);
        out[index++]=v10::normal(seed,path,year,country,20);
    }
}
