#include "/home/roomhacker/worktrees/ai-race/v10-regime-search-20261212/versions/v10_coalition/kernel.cpp"

extern "C" void numerical_shocks_v10(uint64_t seed,int paths,int years,int countries,double*out) {
    const int channels[26]={0,1,3,4,8,11,12,30,31,32,33,34,35,40,140,141,142,143,144,145,146,147,148,149,150,151};
    size_t index=0;
    for(int path=0;path<paths;++path)for(int year=0;year<years;++year)for(int country=0;country<countries;++country){
        for(int channel:channels)out[index++]=v10::uniform(seed,path,year,country,channel);
        for(int channel=20;channel<=25;++channel)out[index++]=v10::normal(seed,path,year,country,channel);
    }
}
